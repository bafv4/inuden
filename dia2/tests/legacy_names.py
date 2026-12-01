"""照合用：これまでの判定（legacy/src）と pickle（legacy/data）の駅名を、いまの駅名に読みかえる。
legacy は前のまま残すので（中のファイルは書きかえない）、駅名を改めたら、ここに「前の名前 → いまの名前」を足す。
  2026-11-29 本人「高砂町を栄（さかえ）に改名してください」
"""
NEW = {"高砂町": "栄町"}                  # 前の名前 → いまの名前
OLD = {v: k for k, v in NEW.items()}    # いまの名前 → 前の名前


def n(x):
    """駅名をいまの名前に（駅名でないものはそのまま）"""
    return NEW.get(x, x) if isinstance(x, str) else x


def o(x):
    """駅名を前の名前に（legacy の判定に渡すとき）"""
    return OLD.get(x, x) if isinstance(x, str) else x


def nw(v):
    """入れ物（list・tuple・set・dict）の中の駅名を、いまの名前にした写し"""
    if isinstance(v, str): return n(v)
    if isinstance(v, list): return [nw(x) for x in v]
    if isinstance(v, tuple): return tuple(nw(x) for x in v)
    if isinstance(v, (set, frozenset)): return type(v)(nw(x) for x in v)
    if isinstance(v, dict): return {nw(k): nw(x) for k, x in v.items()}
    return v
