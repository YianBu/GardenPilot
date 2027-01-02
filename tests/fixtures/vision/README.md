# 视觉回归样本

这些 PNG 供离线测试使用。每张保留 1920 × 1080 的原始坐标系，只拷贝识别所需区域。测试通过 `tests.vision_fixtures.load_frame` 读取三通道 BGR 数据。缺图、解码失败或尺寸错误会使测试失败。

| 样本 | 验证内容 |
| --- | --- |
| `ap_orders` | 刷新次数、材料不足和提交按钮 |
| `ap_commission` | 剩余体力和宝箱倍率选择 |
| `ap_potion_dialog`、`ap_potion_dialog_after` | 恢复原初之流弹窗（三张/两张道具、说明「凝萃原初水滴」/「原初水滴」、原初之流 16/137、取消/使用按钮） |
| `ap_potion_detail`、`ap_potion_detail_max` | 凝萃原初水滴详情（拥有 2 个、输入框 1/2、MAX 与使用按钮） |
| `ap_potion_reward` | 获得弹窗与大月卡领奖同款 `claim_popup` 模板匹配 |
| `sp_parry`、`sp_battle_a`、`sp_battle_b` | 战斗状态、化解提示及两个反例 |
| `sp_marker`、`sp_edge` | 视野内奖励坐标和右侧方向提示 |
| `sp_coffee_heat` | 咖啡工坊 Step3 布粉：亮态「火候控制」按钮触发单次按住，暗态等待 |
| `sp_retry` | 双倍结算、再来一次及其费用 |
| `ww_reward`、`ww_combat_a`、`ww_combat_b` | 区分领取奖励与仍在战斗 |
| `ww_result` | 结算按钮、剩余体力、第五格奖励数量与位置 |

## 更新样本

1. 从空白画布开始，在原坐标复制必要的文字、图标和按钮。检查保留区域，排除玩家名、账号标识、聊天和无关窗口。
2. 用无损 PNG 保存，不附带原图元数据。除 `sp_marker` 外，画布其余部分填黑。
3. `sp_marker` 在纯色背景上会产生干扰轮廓匹配的次峰。背景使用种子 42 生成的 32 × 32 灰度纹理平铺，灰度值为 120 至 144。保留区域的像素保持不变。用原帧交叉验证中心坐标仍为 (783, 563)。
4. 在仓库根目录运行 `python -m unittest discover -s tests`。用不带本机日志和截图的副本验证，保留原有识别阈值和断言。
