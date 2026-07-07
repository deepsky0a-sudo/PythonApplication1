import sqlite3
import json
import pandas as pd

class DBManager:
    def __init__(self, db_path):
        self.db_path = db_path
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            
            # 1. 每日选股池 (精简核心字段，其他指标动态推导)
            conn.execute("""CREATE TABLE IF NOT EXISTS daily_pool (
                strategy_name TEXT, 
                date TEXT, 
                code TEXT, 
                buy_threshold REAL, 
                selection_params TEXT,
                PRIMARY KEY(strategy_name, date, code))""")
                
            # 2. 信号防重发日志
            conn.execute("""CREATE TABLE IF NOT EXISTS signal_log (
                strategy_name TEXT, date TEXT, code TEXT, status TEXT, 
                PRIMARY KEY(strategy_name, date, code))""")
                
            # 3. 实时持仓表
            conn.execute("""CREATE TABLE IF NOT EXISTS positions (
                strategy_name TEXT, code TEXT, buy_date TEXT, buy_time TEXT, 
                buy_price REAL, volume INTEGER, peak_price REAL, 
                PRIMARY KEY(strategy_name, code))""")
                
            # 4. 历史交易记录表
            conn.execute("""CREATE TABLE IF NOT EXISTS trade_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT, strategy_name TEXT, code TEXT,
                buy_date TEXT, sell_date TEXT, buy_price REAL, sell_price REAL,
                volume INTEGER, pnl_amount REAL, pnl_ratio REAL, exit_reason TEXT)""")

            # 对旧版 positions 表的兼容
            cursor = conn.execute("PRAGMA table_info(positions)")
            existing = [row[1] for row in cursor.fetchall()]
            if 'buy_time' not in existing:
                conn.execute('ALTER TABLE positions ADD COLUMN buy_time TEXT')

    def save_pool(self, strategy_name, date, df, selection_params=None):
        if df.empty: return

        with sqlite3.connect(self.db_path) as conn:
            # 清理当日旧数据
            conn.execute("DELETE FROM daily_pool WHERE strategy_name = ? AND date = ?", (strategy_name, date))
            
            df = df.copy()
            df['strategy_name'] = strategy_name
            df['date'] = date
            if selection_params is not None:
                df['selection_params'] = json.dumps(selection_params, ensure_ascii=False)

            # --- 核心：SQLite 动态字段追加 (Schema Evolution) ---
            cursor = conn.execute("PRAGMA table_info(daily_pool)")
            existing_cols = {row[1] for row in cursor.fetchall()}
            
            for col in df.columns:
                if col not in existing_cols:
                    col_type = str(df[col].dtype).lower()
                    if 'int' in col_type or 'bool' in col_type: sql_type = 'INTEGER'
                    elif 'float' in col_type: sql_type = 'REAL'
                    else: sql_type = 'TEXT'
                        
                    try:
                        conn.execute(f"ALTER TABLE daily_pool ADD COLUMN {col} {sql_type}")
                        print(f"    [DB] 自动检测到新指标，新增字段: {col} ({sql_type})")
                    except sqlite3.OperationalError as e:
                        print(f"    [DB] 增加列 {col} 失败: {e}")

            # 写入全量指标数据
            df.to_sql('daily_pool', conn, if_exists='append', index=False)

    def record_trade(self, s_name, code, b_date, s_date, b_price, s_price, vol, reason):
        pnl_amount = (s_price - b_price) * vol
        pnl_ratio = (s_price / b_price - 1) * 100 if b_price > 0 else 0
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""INSERT INTO trade_history 
                (strategy_name, code, buy_date, sell_date, buy_price, sell_price, volume, pnl_amount, pnl_ratio, exit_reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (s_name, code, b_date, s_date, b_price, s_price, vol, pnl_amount, pnl_ratio, reason))
            conn.execute("DELETE FROM positions WHERE strategy_name = ? AND code = ?", (s_name, code))

    def update_peak(self, s_name, code, peak):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("UPDATE positions SET peak_price = ? WHERE strategy_name = ? AND code = ?", (peak, s_name, code))

    def mark_signal_sent(self, s_name, date, code):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("INSERT OR REPLACE INTO signal_log VALUES (?, ?, ?, 'SENT')", (s_name, date, code))

    def is_signal_sent(self, s_name, date, code):
        with sqlite3.connect(self.db_path) as conn:
            res = conn.execute("SELECT 1 FROM signal_log WHERE strategy_name=? AND date=? AND code=?", (s_name, date, code)).fetchone()
            return res is not None