# 使用tqcenter的API函数查看平安银行日线数据示例
from tqcenter import tq

#初始化
tq.initialize(__file__) #所有策略连接通达信客户端都必须调用此函数进行初始化

def get_data():
    #获取平安银行日线前复权收盘数据
    df = tq.get_market_data(
            field_list = ['Close'],
            stock_list = ["000001.SZ"],
            start_time = '20260701',
            end_time = '20260703',
            dividend_type='front',
            period='1d',
        )
    print(df)

def send_message():
    from tqcenter import tq
    tq.initialize(__file__)
    msg_str = "这是第一行. | 这是第二行. "
    tq.send_message(msg_str)

def get_gb():
    gb_info = tq.get_gb_info(stock_code = '688318.SH', date_list=['20260702','20260703'], count=2)
    print(gb_info)

if __name__ == '__main__':
    #send_message()
    get_gb()