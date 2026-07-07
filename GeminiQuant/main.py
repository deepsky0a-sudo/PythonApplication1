import sys, signal, yaml, os, time, datetime
from module_a_selector import run_selector
from module_b_engine import TradeEngine

engine = None

def signal_handler(sig, frame):
    if engine and engine.running: engine.stop()
    sys.exit(0)

def main():
    global engine
    signal.signal(signal.SIGINT, signal_handler)
    
    # 将读取配置放在循环外，如果运行时修改了配置，下次重启生效即可
    with open("config.yaml", 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)
        
    if not os.path.exists("data"): os.makedirs("data")

    while True:
        os.system('cls' if os.name == 'nt' else 'clear')
        print("="*45)
        print(f"  Gemini Quant 多策略系统  [{datetime.datetime.now().strftime('%H:%M:%S')}]")
        print("="*45)
        print("  1. 执行盘后选股 (模块A - 多策略)")
        print("  2. 启动盘中交易 (模块B - 并发监控)")
        print("  3. 退出程序")
        print("="*45)
        
        choice = input("请输入指令 (1/2/3): ")
        
        if choice == '1':
            strategies = config.get('strategies', [])
            if not strategies:
                print("\n[错误] config.yaml 中未找到任何策略配置 (strategies)。")
                input("\n回车继续...")
                continue
                
            print("\n" + "-"*30)
            print("请选择要执行的选股策略：")
            print("  0. [执行全部策略]")
            for i, strat in enumerate(strategies):
                print(f"  {i+1}. {strat['name']} (类型: {strat['type']})")
            print("-" * 30)
            
            sub_choice = input("请输入对应序号: ")
            
            target_strategy = None
            if sub_choice == '0':
                target_strategy = "ALL"
            elif sub_choice.isdigit() and 1 <= int(sub_choice) <= len(strategies):
                target_strategy = strategies[int(sub_choice)-1]['name']
            else:
                print("\n[提示] 无效输入，已取消。")
                input("\n回车继续...")
                continue
                
            # 传递整个 config 和 目标策略名称
            run_selector(config, target_strategy)
            input("\n选股流程结束，回车返回主菜单...")
            
        elif choice == '2':
            if engine is not None: engine.stop()
            engine = TradeEngine(config)
            if engine.start():
                print("\n" + ">"*12 + " 交易引擎正在并发监控中 " + "<"*12)
                print("提示：按 Ctrl+C 可安全停止交易引擎并返回。")
                try:
                    while engine.running: time.sleep(1)
                except KeyboardInterrupt: 
                    engine.stop()
                    input("\n引擎已停止，回车返回主菜单...")
            else: 
                input("\n启动失败，按回车返回...")
                
        elif choice == '3': 
            break

if __name__ == "__main__": 
    main()
