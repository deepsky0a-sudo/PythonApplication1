from xtquant import xtdata
from datetime import datetime

xtdata.enable_hello = False

def download_history_data():
    all_codes = xtdata.get_stock_list_in_sector('沪深A股')
    total = len(all_codes)
    c = 1
    down_start_time = datetime.now()
    print(f'>>> 开始增量下载历史数据，时间: {down_start_time.strftime('%Y-%m-%d %H:%M:%S')}')
    for code in all_codes:
        if c % 10 == 0:
            print(f'>>> 下载进度：{c}/{total}')
        xtdata.download_history_data(code, '1d', incrementally=True)
        c += 1
    print('>>> 下载完成')
    print(f">>> 结束时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  消耗时长：{datetime.now() - down_start_time}秒")

def get_data():
    # 直接从本地文件批量读取历史数据
    data = xtdata.get_local_data(
        field_list=['close', 'volume'],
        stock_list=['000777.SZ', '600000.SH'],
        period='1d',
        count = 1
        #start_time='20230101',
        #end_time='20231231'
    )
    print(data['000777.SZ']['close'])

def test():
    down_start_time = datetime.now()
    print(f">>> 开始增量下载历史数据，时间: {down_start_time.strftime('%Y-%m-%d %H:%M:%S')}")

if __name__ == '__main__':
    #download_history_data()
    #get_data()
    test()