import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from engine.strategy.rtp_table import ALL_DRAWS, exact_distribution


@dataclass(frozen=True)
class PlayTemplateResult:
    template_id: str
    name: str
    play_type: str
    tickets_count: int
    cost_rmb: int
    theoretical_hit_prob: float
    single_hit_prize_rmb: int
    expected_return_rate: float
    note: str
    exact_sigma_rmb: float = 0.0
    payout_pmf: List[dict] = field(default_factory=list)


def _single_tier_pmf(hit_prob: float, prize: int, tier: str) -> Tuple[List[dict], float]:
    miss_prob = round(1.0 - hit_prob, 9)
    pmf = [
        {"payout": 0, "prob": miss_prob, "tier": None},
        {"payout": prize, "prob": round(hit_prob, 9), "tier": tier},
    ]
    exp = hit_prob * prize
    var = hit_prob * (prize ** 2) - exp ** 2
    return pmf, round(math.sqrt(max(0.0, var)), 4)


def evaluate_play_template(
    template_id: str,
    promo_uplift_zhixuan: int = 0,
    promo_uplift_zu3: int = 0,
    promo_uplift_zu6: int = 0,
) -> PlayTemplateResult:
    """计算彩民圈常见包号手法的精确注数、成本、理论命中率、单次奖金、精确PMF与标准差。"""
    p_zx = 1040 + promo_uplift_zhixuan
    p_z3 = 346 + promo_uplift_zu3
    p_z6 = 173 + promo_uplift_zu6

    def _mk_single(
        tid: str,
        name: str,
        play_type: str,
        tickets: int,
        cost: int,
        hit_prob: float,
        prize: int,
        note: str,
    ) -> PlayTemplateResult:
        pmf, sigma = _single_tier_pmf(hit_prob, prize, play_type)
        return PlayTemplateResult(
            template_id=tid,
            name=name,
            play_type=play_type,
            tickets_count=tickets,
            cost_rmb=cost,
            theoretical_hit_prob=round(hit_prob, 4),
            single_hit_prize_rmb=prize,
            expected_return_rate=round((hit_prob * prize) / cost, 4),
            note=note,
            exact_sigma_rmb=sigma,
            payout_pmf=pmf,
        )

    # 一胆全拖（55注/110元）：固定胆码 0，买齐含 0 的全部组六36注 + 组三18注 + 豹子1注
    # 1000个开奖号中：含恰好1个0且另两位不同=216注(中组六)，含恰好2个0=27注或含1个0且另两位相同=27注共54注(中组三)，000=1注(中豹子)
    def _one_dan_prize(d: Tuple[int, int, int]) -> int:
        if 0 not in d:
            return 0
        u = len(set(d))
        if u == 1:
            return p_zx
        if u == 2:
            return p_z3
        return p_z6

    def _one_dan_tier(d: Tuple[int, int, int]) -> Optional[str]:
        if 0 not in d:
            return None
        u = len(set(d))
        return "zhixuan" if u == 1 else ("zu3" if u == 2 else "zu6")

    mix_dist = exact_distribution(_one_dan_prize, cost=110, tier_fn=_one_dan_tier)

    templates: Dict[str, PlayTemplateResult] = {
        "dabao_1pos": _mk_single(
            "dabao_1pos", "大包（一码定位包号）", "zhixuan", 100, 200, 0.10, p_zx,
            "固定某一位1个数字，包其余两位00-99共100注",
        ),
        "xiaobao_2pos": _mk_single(
            "xiaobao_2pos", "小包（二码定位包号）", "zhixuan", 10, 20, 0.01, p_zx,
            "固定两位数字，包第三位0-9共10注",
        ),
        "half_pack_1_8": _mk_single(
            "half_pack_1_8", "1/8 大小半包（5×5×5）", "zhixuan", 125, 250, 0.125, p_zx,
            "每位选大(5-9)或小(0-4)5码，理论间隔8期",
        ),
        "kill1_pack9_zu6": _mk_single(
            "kill1_pack9_zu6", "杀一包九（9码组六全包）", "zu6", 84, 168, 84 * 6 / 1000.0, p_z6,
            "杀掉1个不看好的数字，剩余9码组六全包（C(9,3)=84注）",
        ),
        "pick5_zu6": _mk_single(
            "pick5_zu6", "10选5半包组六（5码组六）", "zu6", 10, 20, 10 * 6 / 1000.0, p_z6,
            "剔除5个号留5码组六复式（C(5,3)=10注），贴合20元预算上限",
        ),
        "pick5_zu3": _mk_single(
            "pick5_zu3", "10选5半包组三（5码组三）", "zu3", 20, 40, 20 * 3 / 1000.0, p_z3,
            "留5码包组三（5×4=20注）",
        ),
        "two_dan_all_tuo_zu6": _mk_single(
            "two_dan_all_tuo_zu6", "双胆全拖（组六）", "zu6", 8, 16, 8 * 6 / 1000.0, p_z6,
            "定2个胆码拖其余8码，仅8注16元，适合低预算体验",
        ),
        "one_dan_all_tuo_mix": PlayTemplateResult(
            template_id="one_dan_all_tuo_mix",
            name="一胆全拖（组六+组三+豹子）",
            play_type="mix",
            tickets_count=55,
            cost_rmb=110,
            theoretical_hit_prob=round(mix_dist["hit_prob"], 4),
            single_hit_prize_rmb=p_z6,
            expected_return_rate=mix_dist["rtp"],
            note="含组六36注+组三18注+豹子1注，只要开奖含该胆码即中（组六/组三/豹子分别派奖）",
            exact_sigma_rmb=mix_dist["exact_sigma_rmb"],
            payout_pmf=mix_dist["payout_pmf"],
        ),
    }

    if template_id not in templates:
        raise ValueError(f"未知的手法模板: {template_id}")
    return templates[template_id]


def list_all_templates(
    promo_uplift_zhixuan: int = 0,
    promo_uplift_zu3: int = 0,
    promo_uplift_zu6: int = 0,
) -> List[dict]:
    ids = [
        "two_dan_all_tuo_zu6",
        "pick5_zu6",
        "xiaobao_2pos",
        "pick5_zu3",
        "one_dan_all_tuo_mix",
        "kill1_pack9_zu6",
        "dabao_1pos",
        "half_pack_1_8",
    ]
    return [
        evaluate_play_template(
            tid,
            promo_uplift_zhixuan=promo_uplift_zhixuan,
            promo_uplift_zu3=promo_uplift_zu3,
            promo_uplift_zu6=promo_uplift_zu6,
        ).__dict__
        for tid in ids
    ]


def _build_variance_profile(
    profile_id: str,
    name: str,
    tickets_count: int,
    cost_rmb: int,
    hit_prob: float,
    single_hit_prize_rmb: int,
    risk_level: str,
    note: str,
    payout_pmf: Optional[List[dict]] = None,
    exact_sigma_rmb: Optional[float] = None,
    expected_payout_rmb: Optional[float] = None,
    tier: Optional[str] = None,
) -> dict:
    """精确计算单期离散分布的期望盈亏、标准差与 95% 分位最长连黑期数。"""
    exp_payout = expected_payout_rmb if expected_payout_rmb is not None else hit_prob * single_hit_prize_rmb
    exp_net = exp_payout - cost_rmb
    if exact_sigma_rmb is not None:
        std_dev = exact_sigma_rmb
    else:
        std_dev = single_hit_prize_rmb * math.sqrt(hit_prob * (1.0 - hit_prob))
    if payout_pmf is None:
        payout_pmf = [
            {"payout": 0, "prob": round(1.0 - hit_prob, 9), "tier": None},
            {"payout": single_hit_prize_rmb, "prob": round(hit_prob, 9), "tier": tier},
        ]
    p95_miss_streak = math.ceil(math.log(0.05) / math.log(1.0 - hit_prob)) if hit_prob < 1.0 else 0
    return {
        "profile_id": profile_id,
        "name": name,
        "tickets_count": tickets_count,
        "cost_rmb": cost_rmb,
        "hit_prob": round(hit_prob, 4),
        "single_hit_prize_rmb": single_hit_prize_rmb,
        "expected_payout_rmb": round(exp_payout, 2),
        "expected_net_rmb": round(exp_net, 2),
        "expected_return_rate": round(exp_payout / cost_rmb, 4),
        "std_dev_rmb": round(std_dev, 2),
        "exact_sigma_rmb": round(std_dev, 4),
        "payout_pmf": payout_pmf,
        "p95_max_miss_streak": p95_miss_streak,
        "risk_level": risk_level,
        "note": note,
    }


def compute_variance_profiles(lottery: str, budget_cap_rmb: int = 20) -> List[dict]:
    """在 <= 20 元同等娱乐预算下，对比不同玩法的精确波动（标准差）与 95% 连黑预期。"""
    profiles: List[dict] = []
    if lottery == "fc3d":
        g1d_counts: Counter = Counter()
        tier_names = {1: "guess_1d_1", 2: "guess_1d_2", 3: "guess_1d_3"}
        table = {1: 2, 2: 12, 3: 230}
        for d in ALL_DRAWS:
            pay = 0
            tc: Dict[str, int] = {}
            for x in (0, 1, 2):
                c = d.count(x)
                if c > 0:
                    pay += table[c]
                    t = tier_names[c]
                    tc[t] = tc.get(t, 0) + 1
            g1d_counts[(pay, tuple(sorted(tc.items())))] += 1
        g1d3_pmf = []
        for (pay, tkey), cnt in sorted(g1d_counts.items()):
            item: dict = {"payout": pay, "prob": round(cnt / 1000.0, 9), "tier": None}
            if tkey:
                item["tiers"] = dict(tkey)
            g1d3_pmf.append(item)
        g1d3_hit = sum(cnt for (pay, _), cnt in g1d_counts.items() if pay > 0) / 1000.0
        g1d3_exp = sum(pay * cnt for (pay, _), cnt in g1d_counts.items()) / 1000.0
        g1d3_sq = sum((pay * pay) * cnt for (pay, _), cnt in g1d_counts.items()) / 1000.0
        g1d3_sigma = math.sqrt(max(0.0, g1d3_sq - g1d3_exp * g1d3_exp))

        profiles.extend([
            _build_variance_profile(
                profile_id="fc3d_hezhi_12_15",
                name="福彩3D · 官方和数 12+15（2注）",
                tickets_count=2,
                cost_rmb=4,
                hit_prob=146 / 1000.0,
                single_hit_prize_rmb=15,
                risk_level="LOW",
                note="3D 结构性最低亏损率组合：返奖率 54.75%（亏损率 45.25%），命中即盈利。",
                payout_pmf=[
                    {"payout": 0, "prob": 0.854, "tier": None},
                    {"payout": 15, "prob": 0.146, "tier": "hezhi_12_15"},
                ],
            ),
            _build_variance_profile(
                profile_id="fc3d_guess1d_3",
                name="福彩3D · 猜1D 3码覆盖（3注）",
                tickets_count=3,
                cost_rmb=6,
                hit_prob=g1d3_hit,
                single_hit_prize_rmb=2,
                risk_level="LOW",
                note="3D 高命中覆盖：开奖号含3码中任一码即返奖（65.7%命中），精确返奖率 52.0%。",
                payout_pmf=g1d3_pmf,
                exact_sigma_rmb=g1d3_sigma,
                expected_payout_rmb=g1d3_exp,
            ),
            _build_variance_profile(
                profile_id="fc3d_1d_10x",
                name="福彩3D · 1D 定位单码（10倍）",
                tickets_count=10,
                cost_rmb=20,
                hit_prob=0.10,
                single_hit_prize_rmb=100,
                risk_level="LOW",
                note="3D 专有低波动选项：猜中指定位置 1 个数字即中，返奖率 50.0%，波动最小。",
            ),
        ])
    if lottery == "pl3":
        profiles.append(
            _build_variance_profile(
                profile_id="pl3_zu6_light",
                name="排列3 · 轻仓组六精选（3注）",
                tickets_count=3,
                cost_rmb=6,
                hit_prob=18 / 1000.0,
                single_hit_prize_rmb=173,
                risk_level="LOW",
                note="轻仓防守档（6元）：将每期期望亏损压低至 2.89 元，本月余额不足常规档时用它收尾。",
                tier="zu6",
            )
        )
    profiles.extend([
        _build_variance_profile(
            profile_id="dantuo_8",
            name="双胆全拖组六（8注）",
            tickets_count=8,
            cost_rmb=16,
            hit_prob=48 / 1000.0,
            single_hit_prize_rmb=173,
            risk_level="LOW",
            note="单期成本低于预算锁（16元），波动温和，适合轻预算体验。",
            tier="zu6",
        ),
        _build_variance_profile(
            profile_id="zu6_10",
            name="10选5 组六复式（10注）",
            tickets_count=10,
            cost_rmb=20,
            hit_prob=60 / 1000.0,
            single_hit_prize_rmb=173,
            risk_level="LOW",
            note="主力低方差方案：平均约 16.7 期中 1 次，体感均衡。",
            tier="zu6",
        ),
        _build_variance_profile(
            profile_id="zu3_10",
            name="组三单式精选（10注）",
            tickets_count=10,
            cost_rmb=20,
            hit_prob=30 / 1000.0,
            single_hit_prize_rmb=346,
            risk_level="MEDIUM",
            note="组三理论仅占 27%，中高波动，连黑 60–99 期属常见概率事件。",
            tier="zu3",
        ),
        _build_variance_profile(
            profile_id="zhixuan_10",
            name="直选单式 / 小包二码（10注）",
            tickets_count=10,
            cost_rmb=20,
            hit_prob=10 / 1000.0,
            single_hit_prize_rmb=1040,
            risk_level="HIGH",
            note="极高波动：与组六数学期望几乎一致，但标准差放大 2.5 倍，连黑可达数百期。",
            tier="zhixuan",
        ),
    ])
    return [p for p in profiles if p["cost_rmb"] <= budget_cap_rmb]
