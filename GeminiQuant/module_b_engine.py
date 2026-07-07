import time
import datetime
import threading
import sqlite3
import pandas as pd
import os
import random
from xtquant import xtdata, xtconstant
from xtquant.xttrader import XtQuantTrader
from xtquant.xttype import StockAccount
from db_manager import DBManager

class TradeEngine:
    def __init__(self, config):
        self.config = config
        self.db = DBManager(config['db']['path'])
        self.acc_id = str(config['qmt']['account_id'])
        self.acc = StockAccount(self.acc_id)
        self.path = config['qmt']['account_path'].replace("\\", "/")
        self.session_id = random.randint(100000, 999999)
        self.trader = XtQuantTrader(self.path, self.session_id)
        self.running = False
        self.active_strategies = [] # 将同时监控所有的策略

    def start(self):
        print(f">>> 建立交易连接 (Session: {self.session_id})...")
        self.trader.start()
        time.sleep(1.5)
        if self.trader.connect() != 0: return False
        if not self.trader.query_stock_asset(self.acc): return False

        xtdata.data_dir = os.path.join(self.path, "datadir").replace("\\", "/")
        today = datetime.datetime.now().strftime('%Y%m%d')
        
        xt_pos_raw = self.trader.query_stock_positions(self.acc)
        xt_pos = {p.stock_code: p.can_use_volume for p in xt_pos_raw}

        # 【核心并发架构】将 config 中所有策略全部加载到引擎
        with sqlite3.connect(self.config['db']['path']) as conn:
            for strat_cfg in self.config.get('strategies', []):
                s_name = strat_cfg['name']
                t_cfg = strat_cfg['trade']
                
                sql = f"SELECT * FROM daily_pool WHERE strategy_name='{s_name}' AND date <= '{today}' ORDER BY date DESC LIMIT 500"
                df = pd.read_sql(sql, conn)
                if df.empty:
                    df = pd.read_sql(f"SELECT * FROM daily_pool WHERE strategy_name='{s_name}' ORDER BY date DESC LIMIT 500", conn)
                
                if df.empty:
                    print(f"提示：策略 [{s_name}] 暂无有效选股池。")
                    continue
                
                s_date = df['date'].iloc[0]
                pool = df[df['date'] == s_date].set_index('code').to_dict('index')
                
                my_pos_df = pd.read_sql(f"SELECT * FROM positions WHERE strategy_name='{s_name}'", conn)
                my_pos = {}
                for _, row in my_pos_df.iterrows():
                    code = row['code']
                    my_pos[code] = {
                        'buy_price': row['buy_price'], 'volume': row['volume'],
                        'peak': row['peak_price'], 'buy_date': row['buy_date'],
                        'buy_time': row.get('buy_time'), 'can_use': xt_pos.get(code, 0)
                    }

                self.active_strategies.append({
                    'config': strat_cfg, 'pool': pool, 'pos': my_pos, 
                    'today_sold': set(), 'date': s_date
                })

        self.running = True
        all_subs = set()
        for s in self.active_strategies:
            all_subs.update(list(s['pool'].keys()) + list(s['pos'].keys()))
            print(f">>> 策略 [{s['config']['name']}] 启动就绪, 持仓: {len(s['pos'])}/{s['config']['trade']['max_position_count']}")
            
        for code in all_subs:
            xtdata.subscribe_quote(code, period='tick', callback=self.on_tick)
        
        threading.Thread(target=self._auto_stop_monitor, daemon=True).start()
        return True

    def on_tick(self, data):
        if not self.running: return
        for code, tick_raw in data.items():
            tick = tick_raw[-1] if isinstance(tick_raw, list) else tick_raw
            if not isinstance(tick, dict): continue
            
            cur_price = tick.get('lastPrice') or tick.get('LastPrice') or 0
            if cur_price <= 0: continue
            
            # 一个 Tick 到来，分发给所有激活的策略进行独立判定
            for s in self.active_strategies:
                self._handle_strategy_logic(s, code, cur_price, tick)

    def _get_safe_price(self, price_list, fallback_price, index=2):
        if len(price_list) > index and price_list[index] > 0: return price_list[index]
        if len(price_list) > 0 and price_list[0] > 0: return price_list[0]
        return fallback_price

    def _handle_strategy_logic(self, s, code, cur_price, tick):
        s_cfg = s['config']
        s_name = s_cfg['name']
        t_cfg = s_cfg['trade']
        
        bid_p = tick.get('bidPrice') or tick.get('BidPrice') or []
        ask_p = tick.get('askPrice') or tick.get('AskPrice') or []

        # ==================== 1. 卖出监控 (保持极限加固风控) ====================
        if code in s['pos']:
            p = s['pos'][code]
            sell_vol = min(p['volume'], p['can_use'])
            if sell_vol <= 0: return
            
            safe_bid = self._get_safe_price(bid_p, cur_price, index=2)
            reason = None
            
            if cur_price <= p['buy_price'] * (1 - t_cfg['stop_loss_pct']):
                reason = "固定止损"
            elif cur_price >= p['buy_price'] * (1 + t_cfg['tp_trigger_pct']):
                if cur_price > p['peak']:
                    p['peak'] = cur_price
                    self.db.update_peak(s_name, code, cur_price)
                if cur_price <= p['peak'] * (1 - t_cfg['pullback_pct']):
                    reason = "移动止盈"
            elif t_cfg.get('force_exit_enabled', False):
                if self.get_hold_trading_days(p['buy_date']) >= t_cfg['max_hold_days']:
                    reason = "到期强平"

            if reason:
                self.trader.order_stock(self.acc, code, xtconstant.STOCK_SELL, sell_vol, xtconstant.FIX_PRICE, safe_bid)
                self.db.record_trade(s_name, code, p['buy_date'], time.strftime('%Y%m%d'), p['buy_price'], safe_bid, sell_vol, reason)
                s['today_sold'].add(code) 
                s['pos'].pop(code)
                print(f"[{s_name}] {reason}: {code} 价格:{safe_bid} 腾出仓位: {len(s['pos'])}/{t_cfg['max_position_count']}")

        # ==================== 2. 买入指令分发器 ====================
        elif code in s['pool']:
            if len(s['pos']) < t_cfg['max_position_count']:
                if code not in s['today_sold']:
                    if not self.db.is_signal_sent(s_name, s['date'], code):
                        
                        pool_info = s['pool'][code]
                        buy_mode = pool_info.get('buy_mode', 'DEFAULT')
                        is_triggered = False
                        
                        # --- 策略A 分支：突破买入 ---
                        if buy_mode == 'DEFAULT':
                            if cur_price >= pool_info.get('buy_threshold', 9999):
                                is_triggered = True
                                
                        # --- 策略B 分支：盘中量价共振买入 ---
                        elif buy_mode == 'INTRADAY_VOL_VWAP':
                            tick_vol = tick.get('volume', 0)
                            tick_amount = tick.get('amount', 0)
                            
                            # 估算日内 VWAP，带百倍容错器解决 QMT 数据单位可能不统一的问题
                            vwap = (tick_amount / tick_vol) if tick_vol > 0 else cur_price
                            if vwap > cur_price * 10: vwap = vwap / 100 # 如果偏移超过10倍，说明 amount 是元，volume是手
                            elif vwap < cur_price / 10: vwap = vwap * 100
                                
                            target_vol_ma5 = pool_info.get('vol_ma5', float('inf'))
                            
                            # 【满足你提的要求】：成交量大于前5日平均，且最新价在盘中均价之上
                            if tick_vol > target_vol_ma5 and cur_price > vwap:
                                is_triggered = True

                        # --- 执行下单 ---
                        if is_triggered:
                            safe_ask = self._get_safe_price(ask_p, cur_price, index=2)
                            vol = int(t_cfg['single_stock_limit'] / safe_ask / 100) * 100
                            
                            if vol >= 100:
                                oid = self.trader.order_stock(self.acc, code, xtconstant.STOCK_BUY, vol, xtconstant.FIX_PRICE, safe_ask)
                                if oid > 0:
                                    actual_buy_price = safe_ask
                                    self.db.mark_signal_sent(s_name, s['date'], code)
                                    today = time.strftime('%Y%m%d')
                                    buy_time = datetime.datetime.now().strftime('%H:%M:%S')
                                    
                                    with sqlite3.connect(self.config['db']['path']) as conn:
                                        conn.execute("INSERT OR REPLACE INTO positions VALUES (?, ?, ?, ?, ?, ?, ?)", 
                                                     (s_name, code, today, buy_time, actual_buy_price, vol, actual_buy_price))
                                                     
                                    s['pos'][code] = {
                                        'buy_price': actual_buy_price, 'volume': vol, 'peak': actual_buy_price, 
                                        'buy_date': today, 'buy_time': buy_time, 'can_use': 0
                                    }
                                    print(f"[{s_name}] ({buy_mode}) 买入触发: {code} 价格: {actual_buy_price}")

    def get_hold_trading_days(self, buy_date_str):
        try:
            return len(xtdata.get_trading_dates("SH", start_time=buy_date_str, end_time=time.strftime('%Y%m%d'))) - 1
        except: return 0

    def _auto_stop_monitor(self):
        while self.running:
            now_time = datetime.datetime.now().time()
            if datetime.time(9, 0) <= now_time <= datetime.time(15, 5) and now_time > datetime.time(15, 2):
                self.stop()
            time.sleep(30)

    def stop(self):
        self.running = False
        self.trader.stop()