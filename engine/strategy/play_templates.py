import math
from dataclasses import dataclass
from typing import Dict, List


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


def evaluate_play_template(
    template_id: str,
    promo_uplift_zhixuan: int = 0,
    promo_uplift_zu3: int = 0,
    promo_uplift_zu6: int = 0,
) -> PlayTemplateResult:
    """计算彩民圈常见包号手法的精确注数、成本、理论命中率与单次命中奖金。"""
    p_zx = 1040 + promo_uplift_zhixuan
    p_z3 = 346 + promo_uplift_zu3
    p_z6 = 173 + promo_uplift_zu6

    templates: Dict[str, PlayTemplateResult] = {
        "dabao_1pos": PlayTemplateResult(
            template_id="dabao_1pos",
            name="大包（一码定位包号）",
            play_type="zhixuan",
            tickets_count=100,
            cost_rmb=200,
            theoretical_hit_prob=0.10,
            single_hit_prize_rmb=p_zx,
            expected_return_rate=round((0.10 * p_zx) / 200, 4),
            note="固定某一位1个数字，包其余两位00-99共100注",
        ),
        "xiaobao_2pos": PlayTemplateResult(
            template_id="xiaobao_2pos",
            name="小包（二码定位包号）",
            play_type="zhixuan",
            tickets_count=10,
            cost_rmb=20,
            theoretical_hit_prob=0.01,
            single_hit_prize_rmb=p_zx,
            expected_return_rate=round((0.01 * p_zx) / 20, 4),
            note="固定两位数字，包第三位0-9共10注",
        ),
        "half_pack_1_8": PlayTemplateResult(
            template_id="half_pack_1_8",
            name="1/8 大小半包（5×5×5）",
            play_type="zhixuan",
            tickets_count=125,
            cost_rmb=250,
            theoretical_hit_prob=0.125,
            single_hit_prize_rmb=p_zx,
            expected_return_rate=round((0.125 * p_zx) / 250, 4),
            note="每位选大(5-9)或小(0-4)5码，理论间隔8期",
        ),
        "kill1_pack9_zu6": PlayTemplateResult(
            template_id="kill1_pack9_zu6",
            name="杀一包九（9码组六全包）",
            play_type="zu6",
            tickets_count=84,
            cost_rmb=168,
            theoretical_hit_prob=round(84 * 6 / 1000, 4),
            single_hit_prize_rmb=p_z6,
            expected_return_rate=round(((84 * 6 / 1000) * p_z6) / 168, 4),
            note="杀掉1个不看好的数字，剩余9码组六全包（C(9,3)=84注）",
        ),
        "pick5_zu6": PlayTemplateResult(
            template_id="pick5_zu6",
            name="10选5半包组六（5码组六）",
            play_type="zu6",
            tickets_count=10,
            cost_rmb=20,
            theoretical_hit_prob=round(10 * 6 / 1000, 4),
            single_hit_prize_rmb=p_z6,
            expected_return_rate=round(((10 * 6 / 1000) * p_z6) / 20, 4),
            note="剔除5个号留5码组六复式（C(5,3)=10注），贴合20元预算上限",
        ),
        "pick5_zu3": PlayTemplateResult(
            template_id="pick5_zu3",
            name="10选5半包组三（5码组三）",
            play_type="zu3",
            tickets_count=20,
            cost_rmb=40,
            theoretical_hit_prob=round(20 * 3 / 1000, 4),
            single_hit_prize_rmb=p_z3,
            expected_return_rate=round(((20 * 3 / 1000) * p_z3) / 40, 4),
            note="留5码包组三（5×4=20注）",
        ),
        "two_dan_all_tuo_zu6": PlayTemplateResult(
            template_id="two_dan_all_tuo_zu6",
            name="双胆全拖（组六）",
            play_type="zu6",
            tickets_count=8,
            cost_rmb=16,
            theoretical_hit_prob=round(8 * 6 / 1000, 4),
            single_hit_prize_rmb=p_z6,
            expected_return_rate=round(((8 * 6 / 1000) * p_z6) / 16, 4),
            note="定2个胆码拖其余8码，仅8注16元，适合低预算体验",
        ),
        "one_dan_all_tuo_mix": PlayTemplateResult(
            template_id="one_dan_all_tuo_mix",
            name="一胆全拖（组六+组三+豹子）",
            play_type="mix",
            tickets_count=55,
            cost_rmb=110,
            theoretical_hit_prob=0.271,
            single_hit_prize_rmb=p_z6,
            expected_return_rate=0.528,
            note="含组六36注+组三18注+豹子1注，只要开奖含该胆码即中",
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
) -> dict:
    """精确计算单期离散分布的期望盈亏、标准差与 95% 分位最长连黑期数。"""
    exp_payout = hit_prob * single_hit_prize_rmb
    exp_net = exp_payout - cost_rmb
    std_dev = single_hit_prize_rmb * math.sqrt(hit_prob * (1.0 - hit_prob))
    p95_miss_streak = math.ceil(math.log(0.05) / math.log(1.0 - hit_prob))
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
        "p95_max_miss_streak": p95_miss_streak,
        "risk_level": risk_level,
        "note": note,
    }


def compute_variance_profiles(lottery: str, budget_cap_rmb: int = 20) -> List[dict]:
    """在 <= 20 元同等娱乐预算下，对比不同玩法的精确波动（标准差）与 95% 连黑预期。"""
    profiles: List[dict] = []
    if lottery == "fc3d":
        profiles.append(
            _build_variance_profile(
                profile_id="fc3d_1d_10x",
                name="福彩3D · 1D 定位单码（10倍）",
                tickets_count=10,
                cost_rmb=20,
                hit_prob=0.10,
                single_hit_prize_rmb=100,
                risk_level="LOW",
                note="3D 专有低波动选项：猜中指定位置 1 个数字即中，返奖率 50.0%，波动最小。",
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
        ),
    ])
    return [p for p in profiles if p["cost_rmb"] <= budget_cap_rmb]
