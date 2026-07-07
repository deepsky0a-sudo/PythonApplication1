import pandas as pd
from xtquant import xtdata
import datetime, yaml, os
from db_manager import DBManager

class MultiStrategySelector:
    def __init__(self, config, target_strategy="ALL"):
        self.config = config
        self.target_strategy = target_strategy  # 新增：目标策略名称
        self.db = DBManager(config['db']['path'])

    def run(self):
        xtdata.data_dir = os.path.join(self.config['qmt']['account_path'], "datadir").replace("\\", "/")
        print(f"\n>>> [本地模式] 路径: {xtdata.data_dir}")
        
        all_codes = xtdata.get_stock_list_in_sector("沪深A股")
        if not all_codes: return
        print(f">>> 获取股票列表: {len(all_codes)} 只")

        # 拉取盘后数据
        raw_data = xtdata.get_market_data_ex(
            field_list=['open', 'high', 'low', 'close', 'volume', 'amount'],
            stock_list=all_codes, period='1d', count=45, dividend_type='front', fill_data=True)
        
        if not raw_data or not isinstance(raw_data, dict): return
        print(f">>> 成功加载本地标的: {len(raw_data)} 只")

        strategies = self.config.get('strategies', [])
        
        # 遍历执行策略
        for strat_cfg in strategies:
            s_name = strat_cfg['name']
            s_type = strat_cfg['type']
            
            # 【核心逻辑】如果是单选模式，跳过非目标策略
            if self.target_strategy != "ALL" and s_name != self.target_strategy:
                continue
                
            print(f"\n>>> =========================================")
            print(f">>> 正在计算策略 [{s_name}] (类型: {s_type})")
            print(f">>> =========================================")
            
            if s_type == 'pullback':
                self._run_pullback_logic(s_name, strat_cfg['factors'], raw_data)
            elif s_type == 'intraday_volume':
                self._run_volume_breakout_logic(s_name, strat_cfg['factors'], raw_data)

    def _run_pullback_logic(self, strategy_name, f_cfg, raw_data):
        candidates = []
        for code, df in raw_data.items():
            if df is None or len(df) < 30: continue
            try:
                df['ma5'] = df['close'].rolling(window=5).mean()
                df['ma10'] = df['close'].rolling(window=10).mean()
                df['ma20'] = df['close'].rolling(window=20).mean()
                df['vol_ma10'] = df['volume'].rolling(window=10).mean()
                df['amt_ma5'] = df['amount'].rolling(window=5).mean()
                last_row = df.iloc[-1]
                
                if f_cfg.get('filter_st', True) and 'ST' in (xtdata.get_instrument_detail(code) or {}).get('InstrumentName', ''): continue
                if f_cfg.get('filter_kc', True) and code.startswith(('688', '689')): continue
                if f_cfg.get('filter_bj', True) and code.startswith(('4', '8')): continue
                if last_row['amt_ma5'] < f_cfg.get('min_amount', 100000000): continue

                if not (last_row['ma10'] > last_row['ma20']): continue 
                recent_10 = df.iloc[-10:]
                surge_days = recent_10[(recent_10['close'] / recent_10['open'] > 1.045) & (recent_10['volume'] > 1.5 * recent_10['vol_ma10'])]
                if surge_days.empty: continue 
                
                if last_row['close'] > last_row['ma10'] * 1.05 or last_row['close'] < last_row['ma10'] * 0.98 or last_row['close'] > last_row['ma5']: continue

                candidates.append({
                    'code': code, 
                    'score': round((surge_days['volume'] / surge_days['vol_ma10']).max(), 2),
                    'buy_threshold': round(last_row['high'], 2),
                    'buy_mode': 'DEFAULT', 
                    'ma10': round(last_row['ma10'], 2)
                })
            except: continue

        self._save_results(strategy_name, candidates, f_cfg)

    def _run_volume_breakout_logic(self, strategy_name, f_cfg, raw_data):
        candidates = []
        for code, df in raw_data.items():
            if df is None or len(df) < 10: continue
            try:
                if f_cfg.get('filter_st', True) and 'ST' in (xtdata.get_instrument_detail(code) or {}).get('InstrumentName', ''): continue
                if f_cfg.get('filter_kc', True) and code.startswith(('688', '689')): continue
                if f_cfg.get('filter_bj', True) and code.startswith(('4', '8')): continue

                vol_t1 = df['volume'].iloc[-1]
                vol_t2 = df['volume'].iloc[-2]
                
                # 【新增防护】如果 T-2 没成交量（如停牌/数据异常），则跳过，避免除以0报错
                if vol_t2 <= 0: continue
                
                # 条件：最近一个交易日的成交量 > 上一个交易日成交量 * 5
                if vol_t1 <= vol_t2 * 5: continue
                
                vol_ma5 = df['volume'].iloc[-5:].mean()

                candidates.append({
                    'code': code, 
                    'score': round(vol_t1 / vol_t2, 2), # 此时 vol_t2 绝对不为0，可以安全相除
                    'buy_threshold': 0.0, 
                    'buy_mode': 'INTRADAY_VOL_VWAP',
                    'vol_ma5': float(vol_ma5) 
                })
            except Exception as e: 
                continue

        self._save_results(strategy_name, candidates, f_cfg)

    def _save_results(self, strategy_name, candidates, f_cfg):
        if not candidates:
            print(f"    - [{strategy_name}] 无匹配标的。")
            return
        df_all = pd.DataFrame(candidates).sort_values(by='score', ascending=False)
        final = df_all.head(f_cfg.get('max_pool_size', 20))
        target_date = self._get_target_date()
        self.db.save_pool(strategy_name, target_date, final, selection_params=f_cfg)
        print(f"    - [{strategy_name}] 成功筛选并落库 {len(final)} 只标的，日期: {target_date}")

    def _get_target_date(self):
        now = datetime.datetime.now()
        target = now if now.hour < 15 else now + datetime.timedelta(days=1)
        while target.weekday() >= 5: target += datetime.timedelta(days=1)
        return target.strftime('%Y%m%d')

# 接口更新：接收 config 和 target_strategy
def run_selector(config, target_strategy="ALL"):
    MultiStrategySelector(config, target_strategy).run()