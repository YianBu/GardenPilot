"""活动共享的单笔领取预算检查；每个玩法仍自行核验页面和费用。"""

# GardenPilot：领取次数设为该值时，每次只在余额足够支付单笔费用时领取。
AUTO = '自动（剩余行程≥单笔消耗）'


def claim_allowed(config, budget, cost):
    """只认本轮领取次数，禁止旧开关、非整笔余额或超出次数的金额触发消费。"""
    count = config.get('领取次数', 0)
    if count == AUTO:
        return (type(budget) is int and 0 < budget and budget % cost == 0)
    return (type(count) is int and 1 <= count <= 10
            and type(budget) is int and 0 < budget <= count * cost and budget % cost == 0)
