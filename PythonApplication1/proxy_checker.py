import asyncio
import aiohttp
from aiohttp_socks import ProxyConnector
import time
import os
import argparse
import sys
import csv

# 稳定的测试地址
TEST_URL = "http://api.ipify.org?format=json"
TIMEOUT = aiohttp.ClientTimeout(total=12)
CONCURRENCY = 100 # 并发限制

async def check_proxy(proxy_url, semaphore):
    """检测代理并返回 (url, status, latency)"""
    async with semaphore:
        try:
            # 自动支持 socks4://, socks5://, http://, https://
            connector = ProxyConnector.from_url(proxy_url, ssl=False)
            
            start_time = time.perf_counter()
            async with aiohttp.ClientSession(connector=connector, timeout=TIMEOUT) as session:
                async with session.get(TEST_URL) as response:
                    if response.status == 200:
                        # 只有在请求成功且状态码为 200 时才计算延迟
                        end_time = time.perf_counter()
                        latency = int((end_time - start_time) * 1000)
                        print(f"[✅ 有效] {proxy_url:<35} | 延迟: {latency}ms")
                        return proxy_url, True, latency
                    else:
                        return proxy_url, False, 0
        except Exception:
            # 捕获连接失败、超时等
            return proxy_url, False, 0

async def run_task(proxy_list):
    """并发任务调度"""
    semaphore = asyncio.Semaphore(CONCURRENCY)
    tasks = [check_proxy(p, semaphore) for p in proxy_list]
    results = await asyncio.gather(*tasks)
    # 只过滤出成功的，返回 (proxy_url, latency)
    return [(url, lat) for url, status, lat in results if status]

def main():
    parser = argparse.ArgumentParser(description="多协议异步代理检测工具 (支持导出为 CSV)")
    parser.add_argument("-f", "--file", help="从文件读取代理 (每行一个)")
    parser.add_argument("-l", "--list", nargs="+", help="直接输入代理 (空格分隔)")
    parser.add_argument("-o", "--output", default="valid_proxies.csv", help="输出 CSV 文件名 (默认 valid_proxies.csv)")

    args = parser.parse_args()

    # 处理输入
    proxies = []
    mode = ""

    if args.file:
        if os.path.exists(args.file):
            with open(args.file, "r", encoding="utf-8") as f:
                proxies = [line.strip() for line in f if line.strip()]
            mode = "file"
        else:
            print(f"❌ 错误: 找不到文件 {args.file}")
            return
    elif args.list:
        proxies = args.list
        mode = "list"
    else:
        # 默认演示数据
        proxies = [
            "socks5://74.95.1.114:33108",
            "socks4://74.95.1.114:33108",
            "http://74.103.66.15:443",
            "https://74.103.66.15:443"
        ]
        mode = "list"
        print("提示: 未提供输入源，正在使用默认演示代理...")

    print(f"🚀 开始检测 {len(proxies)} 个代理 (并发限制: {CONCURRENCY})...")
    print("-" * 65)

    # 适配 Windows 的异步策略
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    
    start_all = time.time()
    valid_results = asyncio.run(run_task(proxies))
    end_all = time.time()

    print("-" * 65)
    print(f"🏁 检测完成! 耗时: {round(end_all - start_all, 2)}s")
    print(f"📊 统计: 总数 {len(proxies)} | 有效 {len(valid_results)} | 失败 {len(proxies) - len(valid_results)}")

    # 处理结果输出
    if mode == "file":
        # 确保输出文件名以 .csv 结尾
        output_file = args.output if args.output.endswith('.csv') else args.output + ".csv"
        
        try:
            with open(output_file, "w", newline='', encoding="utf-8") as f:
                writer = csv.writer(f)
                # 写入表头
                writer.writerow(["Proxy", "Latency(ms)"])
                # 写入数据
                for proxy, latency in valid_results:
                    writer.writerow([proxy, latency])
            print(f"💾 有效代理及其延迟已保存至: {output_file}")
        except Exception as e:
            print(f"❌ 保存文件失败: {e}")
    else:
        # 列表模式直接在终端展示
        if valid_results:
            print("\n[可用代理列表]")
            print(f"{'Proxy Address':<40} | {'Latency':<10}")
            print("-" * 55)
            for proxy, latency in valid_results:
                print(f"{proxy:<40} | {latency}ms")

if __name__ == "__main__":
    main()