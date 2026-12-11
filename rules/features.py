"""机制注册表。新模块可实现 reset、tick、on_attack、on_hit、snapshot。"""
from rules.loot import CrateRule
from rules.regen import RegenRule
from rules.supply import SupplyRule
from rules.combo import ComboRule
from rules.boost import BoostRule
from rules.forms import FormRule

def make_features(no_crates=False):
    # --no-crates 只关闭箱子，生命回复默认常开（与 develop 的行为一致）。
    features = [] if no_crates else [CrateRule()]
    return [*features, RegenRule(), SupplyRule(), ComboRule(), BoostRule(), FormRule()]
