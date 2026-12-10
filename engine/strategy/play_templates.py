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
