# -*- coding: utf-8 -*-
"""Build v6: retranslation integration using the original natural Chinese corpus
(data/translation/out/*.zh.jsonl) with minimal substitutions needed to fit the game's
2,721 glyph slots, plus carrier-slot font rendering.

Outputs:
  data/translation_v6/patch_map_*.json   (carrier-encoded write-back maps)
  data/font/research/atlas_v6.bin        (new font atlas payload)
  data/font/research/font_plan_v6.json
"""
import os, sys, json, glob, base64, re
from collections import Counter
from PIL import Image, ImageDraw, ImageFont

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
sys.path.insert(0, os.path.join(PROJ, "tools"))
import font_build as fb
import jp2simp
import zh_finalize as ZF
from v6_manual_map import MANUAL_SUB
from v6_pref_sub import PREF_SUB

TR = os.path.join(PROJ, "data", "translation")
OUT_MAPS = os.path.join(PROJ, "data", "translation_v6")
FONT_TABLE = os.path.join(PROJ, "data", "font", "research", "ps3_font_table.json")
OUTDIR = os.path.join(PROJ, "data", "font", "research")
FONT_PATH = r"C:\Windows\Fonts\NotoSansSC-VF.ttf"
FONT_SIZE = 30
TOKEN_RE = ZF.TOKEN_RE
PLACE_RE = ZF.PLACE_RE
KANA_RE = ZF.KANA_RE

# UI labels (entry1 path (0,4)) that v4 left untranslated
UI_EXTRA = {
    0: "是", 1: "否", 9: "存档1", 10: "存档2", 11: "存档3",
    14: "%s：%s：%s", 72: "＋", 425: "%s：１",
    16: "开", 17: "关", 20: "有", 21: "无", 29: "全部",
    34: "PS Vita TV模式", 45: "声音测试", 46: "随机", 50: "的",
    64: "道具", 65: "技能", 68: "蓄力", 85: "旁白", 92: "全部",
    109: "回合", 110: "伤害", 115: "道具", 118: "完成回合",
    146: "世界地图", 150: "剧情剧本", 426: "全部",
    657: "读取此存档", 658: "保存到此存档位", 662: "没有存档数据",
    918: "风暴突袭", 919: "可变反击", 921: "跳跃",
    958: "风暴突袭", 959: "可变反击", 961: "动作", 962: "系统",
    1295: "结局",
}

# battle barks (32px dialogue) that were not translated in v4
BARK_TRANS = {
    "くっ、もはや……ここまでか……": "唔、已经……到此为止了吗……",
    "すべて": "全部",
    "げ……ここでそうくるかよ。\nこりゃまいった……": "啧……竟然来这一手。\n这下可糟了……",
    "アイテム": "道具",
    "ストームラッシュ": "风暴突袭",
    "ヴァリアブルカウンター": "可变反击",
    "……ここまでか……": "……到此为止了吗……",
    "ヌウウ……ズルイ……": "唔唔……太狡猾了……",
    "ちょいとなめてかかっちまったかねえ……": "有点太小看他们了……",
    "ここは、あっしらでいただいちまおうか": "这里就由我们拿下吧",
    "あれれ。\nあっしをはめるとは、やってくれるねえ": "哎呀呀。\n竟敢算计我，真有你的",
    "……ありがとう": "……谢谢",
    "もう、めんどくせえとかはなしだな": "别再嫌麻烦了",
    "もはや……ここまでというのか……": "难道……就到此为止了吗……",
    "もう……ここまでかな……": "已经……只能到这里了吗……",
    "ああ……なんということだ……": "啊……怎会如此……",
    "ああ、なんということでしょう……": "啊，怎么会这样……",
    "おいらたち、やられちまうのかなあ……": "我们……要被打败了吗……",
    "あー、やっちまったか……": "啊，搞砸了吗……",
    "……びくとも……せぬ……": "……纹丝不动……",
    "……はめられたか……": "……被算计了吗……",
    "っきしょう……あっけねえ……": "可恶……太脆弱了……",
    "ここまでです……ごめんなさい……": "到此为止了……对不起……",
    "はは……だめだったか……": "哈哈……败了吗……",
    "もっとやりようがあったかしら……": "是不是还有别的办法呢……",
    "もう……どうにもなんねえ……": "已经……无计可施了……",
    "どうにもならないなんて……": "竟然毫无办法……",
    "うわっぷ。\nやってくれるじゃないの": "哇。\n还挺能干的嘛",
    "ふう……なんとかなったな": "呼……总算应付过去了",
    "まだ……できることがあったのに……": "明明……还有能做的事……",
    "ち……あとどれだけ、もたせられるか……": "啧……还能撑多久……",
    "これでいいだろう": "这样就行了吧",
    "ち……。\nこのままやらせてはおけぬな": "啧……。\n不能就这么放任下去",
    "く……どうしてこんなことに……。\nこのままでは……": "唔……怎么会这样……。\n再这样下去……",
    "なぜ、こうなってしまったんだ……": "为什么会变成这样……",
    "こんなはずじゃ……なかったのに……": "明明不该……是这样的……",
    "へえ、おめぇもなかなかのもんじゃねえか": "嘿，你也不赖嘛",
    "……さすがです……": "……果然厉害……",
    "ヤルナ……": "干得好……",
    "イイゾ……": "好啊……",
    "いいんじゃないですか": "不是挺好嘛",
    "さすがですね": "果然厉害",
    "ふむ……たいしたものだ": "嗯……了不起",
    "ちっ……ままならぬものよ": "啧……真是事事不顺",
    "ああ……いいようにされてしまうなんて……": "啊……竟被人任意摆布……",
    "まさか……こんなところで……": "没想到……会在这里……",
    "くっ、どうにもならん……": "唔、无计可施……",
    "ここはいったい……": "这里究竟是……",
    "さようなら……": "再见……",
    "このままではまずいですね……": "这样下去可不妙……",
    "ああ……めんどくせえことになりそうだ": "啊……看来要变成麻烦事了",
    "ガリョウとホウスウのイクサ、\nごヒロウいたしましょう。\nまずはフクヘイでテキをムカえウちます":
        "让我等为雅量与丰崇之战效劳。\n先用伏兵迎击敌人",
    "おマエさんとイッショにタタカうんだ。\nあっしもハりキってやらないとねえ。\nテキさんをメイッパイかきマワしてやろうや":
        "我要和你一起战斗。\n我也得打起精神来。\n把敌人打得团团转",
    "ぬう……このままではいかんな": "唔……这样下去可不行",
    "こりゃあしんどいぜ……。\nちっと、やべえかもな……": "这可真难受……。\n有点不妙啊……",
    "そう、よくわかったわね": "嗯，你倒挺明白",
    "いえ、そういうわけでは……": "不，不是那个意思……",
    "うん……ありがとう": "嗯……谢谢",
    "……ふむ……": "……嗯……",
    "うむ": "嗯",
    "……そう": "……是吗",
    "わからないわ": "我不知道",
    "ああ、あと１つ……": "啊，还有一个……",
    "これで５つ、ようやく……": "这样就五个了，终于……",
}

# system/online messages (large-font UI path): keep borrowed (C-only) style, like v4
SYS_TRANS = {
    "セーブデータがないため、アップロードできません。": "因無存数、無法上伝。",
    "データがありませんでした": "無",
    "オンラインストレージにデータがないため、ダウンロードできません。": "在線存無数、無法下載。",
    "セーブデータ": "存数",
    "トロフィーデータをチェックしています。": "正在確認",
    "トロフィーデータをインストールしています。": "正在更新",
    "ダウンロードコンテンツをチェックしています。": "正在確認下載物",
    "タイムアウトしました": "連接超時",
    "オンラインになりました": "在線",
    "オフラインになりました": "離線",
}

# 35 lowest-frequency selected glyphs replaced by common synonyms so the final text fits
# exactly in the 2,721 glyph slots (all replacements are already-used common chars).
DROP_SUB = {
    "吞": "的", "吩": "的", "听": "的", "启": "的", "员": "的", "啊": "的",
    "亦": "也", "伍": "队", "侣": "伴", "刷": "洗", "剔": "挑", "剪": "切",
    "午": "中", "卸": "解", "吊": "悬", "呸": "哼", "咐": "命", "咽": "下",
    "喻": "比", "圣": "神", "垂": "落", "堵": "塞", "嫂": "姐", "嫩": "柔",
    "孕": "育", "宰": "杀", "寇": "贼", "寒": "冷", "岁": "年", "岌": "危",
    "帷": "幕", "悄": "轻", "悉": "知", "悍": "猛", "惭": "愧",
}
DROP_SUB = {
    "亦": "也", "伍": "队", "侣": "伴", "刷": "洗", "剔": "挑", "剪": "切",
    "午": "中", "卸": "解", "吊": "悬", "吩": "命", "呸": "哼", "咐": "命",
    "咽": "下", "喻": "比", "圣": "神", "垂": "落", "堵": "塞", "嫂": "姐",
    "嫩": "柔", "孕": "育", "宰": "杀", "寇": "贼", "寒": "冷", "岁": "年",
    "岌": "危", "帷": "幕", "悄": "轻", "悉": "知", "悍": "猛", "惭": "愧",
    "憬": "向", "戳": "刺", "扔": "丢", "抡": "挥", "拢": "聚", "拱": "手",
    "拽": "拉", "捣": "闹", "掠": "抢", "措": "乱", "搬": "移", "撕": "裂",
    "撼": "动", "摊": "事", "敲": "打", "梧": "木", "款": "待", "殃": "祸",
    "殆": "尽", "浑": "满", "淌": "流", "淡": "浅", "淹": "水", "炫": "耀",
    "熠": "闪", "獠": "牙", "玷": "污", "疗": "治", "痕": "伤",
    "廓": "轮", "盼": "望", "睹": "见", "瞒": "骗", "瞠": "瞪", "讶": "惊",
    "估": "算", "侈": "奢", "侦": "探", "偿": "还", "凋": "谢", "吝": "惜",
    "哨": "花", "唬": "吓", "噬": "咬", "培": "育", "墟": "废", "审": "查",
    "屡": "频", "岭": "山", "妇": "女", "瘦": "薄",
}



def printable(c):
    return len(c) == 1 and ord(c) >= 0x20 and c != "\x7f"


def load_natural():
    scopes = sorted(os.path.basename(p)[len("manifest_"):-len(".json")]
                    for p in glob.glob(os.path.join(TR, "manifest_*.json")))
    natural = {}   # (scope, id) -> text
    srcs = {}      # (scope, id) -> source text
    for sc in scopes:
        man = json.load(open(os.path.join(TR, f"manifest_{sc}.json"), encoding="utf-8"))
        work = [json.loads(l) for l in open(os.path.join(TR, f"worklist_{sc}.jsonl"), encoding="utf-8")]
        for w in work:
            srcs[(sc, int(w["id"]))] = w["text"]
        for b in man["batches"]:
            base = os.path.basename(b["file"]).replace(".jsonl", "")
            p = os.path.join(TR, "out", base + ".zh.jsonl")
            if not os.path.exists(p):
                continue
            for line in open(p, encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                natural[(sc, int(rec["id"]))] = rec["zh"]
    return scopes, natural, srcs


def main():
    scopes, natural, srcs = load_natural()
    print("scopes:", scopes, "natural entries:", len(natural))

    # font slots / C
    t = json.load(open(FONT_TABLE, encoding="utf-8"))
    chars = t["chars"][7:]
    rects = t["rects"]
    C = set(c for c in chars if c)
    slot_count = len(chars)

    # natural char frequency
    cnt = Counter()
    Z = set()
    for txt in natural.values():
        Z.update(txt)
        for c in txt:
            if printable(c) and c not in C:
                cnt[c] += 1
    Z = {c for c in Z if printable(c)}

    # untranslated displayed rows -> their original chars must stay renderable
    ov4 = set()
    v4maps = {}
    for p in glob.glob(os.path.join(TR, "patch_map_*.json")):
        d = json.load(open(p, encoding="utf-8"))
        v4maps[os.path.basename(p)] = d
        for o in d["overrides"]:
            ov4.add((d["entry"], tuple(o["path"]), o["row"]))
    U = set()
    for line in open(os.path.join(PROJ, "data", "text", "all_rows.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        key = (r["entry"], tuple(r["path"]), r["row"])
        if key in ov4 or r["entry"] in (17336, 17636):
            continue
        if r["entry"] == 1 and tuple(r["path"]) == (0, 5):
            continue
        U.update(r.get("clean") or r.get("text") or "")
    U = {c for c in U if printable(c)}

    # initial capacity estimate
    K = slot_count - len((Z & C) | U)
    outside = sorted(Z - C, key=lambda c: (-cnt[c], c))
    selected = set(outside[:K])
    excluded = outside[K:]
    print(f"Z={len(Z)} Z&C={len(Z & C)} U={len(U)} initial K={K} outside={len(outside)}")

    # substitution map for excluded chars
    st = {}
    for line in open(os.path.join(PROJ, "data", "font", "vendor", "opencc_STCharacters.txt"), encoding="utf-8"):
        p = line.rstrip("\n").split("\t")
        if len(p) >= 2:
            st[p[0]] = p[1].split()
    sub = {}
    allowed = C | selected
    for c in excluded:
        v = PREF_SUB.get(c)
        if v is not None and all((ch in C or ch in selected) for ch in v):
            sub[c] = v
            continue
        v = None
        for x in st.get(c, []):
            if x in C:
                v = x
                break
        if v is None:
            r = ZF._resolve_char(c)
            if r:
                v = r
        if v is None:
            v = MANUAL_SUB.get(c)
        if v:
            sub[c] = v
    unresolved = [c for c in excluded if c not in sub]
    print(f"selected={len(selected)} excluded={len(excluded)} sub={len(sub)} unresolved={len(unresolved)}")
    if unresolved:
        print("unresolved: " + "".join(unresolved)[:200])

    def convert_plain(text):
        out = []
        bad = []
        for c in text:
            if ord(c) < 0x20 or c == "\x7f":
                out.append(c)
                continue
            if c in DROP_SUB:
                out.append(DROP_SUB[c])
                continue
            if c in C or c in selected:
                out.append(c)
            elif c in sub:
                out.append(sub[c])
            else:
                bad.append(c)
        return "".join(out), bad

    # final texts (str with ESC control bytes), per scope/id
    final = {}
    errors = []
    unresolved_all = set()
    for key, txt in natural.items():
        sc, i = key
        src = srcs.get(key, "")
        stoks = [x[0] for x in TOKEN_RE.findall(src)]
        ztoks = [x[0] for x in TOKEN_RE.findall(txt)]
        if sorted(stoks) != sorted(ztoks):
            errors.append((key, "token_mismatch"))
        data = []
        pos = 0
        for m in TOKEN_RE.finditer(txt):
            seg, bad = convert_plain(txt[pos:m.start()])
            data.append(seg)
            data.append(ZF.esc_for(m.group(1), m.group(2)).decode("latin-1"))
            unresolved_all.update(bad)
            pos = m.end()
        seg, bad = convert_plain(txt[pos:])
        data.append(seg)
        unresolved_all.update(bad)
        final[key] = "".join(data)
    print("final texts:", len(final), "unresolved chars:", len(unresolved_all),
          "".join(sorted(unresolved_all))[:100], "token errors:", len(errors))

    # build overrides: start from v4 maps (keeps system rows / skipped rows), update from natural
    overrides = {}  # entry -> {(path,row): text}
    for name, d in v4maps.items():
        e = d["entry"]
        for o in d["overrides"]:
            overrides.setdefault(e, {})[(tuple(o["path"]), o["row"])] = o["text"]

    rows_cache = {}
    fields_cache = {}
    for sc in scopes:
        rows_map = json.load(open(os.path.join(TR, f"rows_{sc}.json"), encoding="utf-8"))
        for i, data in final.items():
            if i[0] != sc:
                continue
            for e, path, row in rows_map.get(str(i[1]), []):
                e = int(e)
                if e not in fields_cache:
                    fields_cache[e] = ZF.table_text_fields(e)
                fi = fields_cache[e].get("/".join(str(x) for x in path))
                if fi is None:
                    continue
                overrides.setdefault(e, {})[(tuple(path), row)] = data

    # entry 22197: natural text grows the raw payload beyond its original stored size
    # (iso_patch prototype cannot grow raw entries) -> keep the v4 text for this one entry
    for _name, _d in v4maps.items():
        if _d["entry"] == 22197:
            for _o in _d["overrides"]:
                overrides.setdefault(22197, {})[(tuple(_o["path"]), _o["row"])] = _o["text"]
            break

    # system/online messages (entry1 path 0,0) keep v4 adapted text (large-font path)
    v4e1 = v4maps.get("patch_map_entry1_entry1.json")
    if v4e1:
        for o in v4e1["overrides"]:
            if tuple(o["path"]) == (0, 0):
                overrides.setdefault(1, {})[(tuple(o["path"]), o["row"])] = o["text"]

    # ---- extras: UI labels (path 0,4) and battle barks that v4 left untranslated ----
    extra_rows = []
    for line in open(os.path.join(PROJ, "data", "text", "all_rows.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        key = (r["entry"], tuple(r["path"]), r["row"])
        if key in ov4 or r["entry"] in (17336, 17636):
            continue
        if r["entry"] == 1 and tuple(r["path"]) == (0, 5):
            continue
        text = r.get("clean") or r.get("text") or ""
        extra_rows.append((r["entry"], tuple(r["path"]), r["row"], text))
    extra_bad = set()
    extra_added = 0
    for e, path, row, text in extra_rows:
        tr = None
        if e == 1 and path == (0, 4):
            tr = UI_EXTRA.get(row)
        elif e == 1 and path in ((0, 0), (0, 1), (0, 2)):
            tr = SYS_TRANS.get(text)
        else:
            tr = BARK_TRANS.get(text)
        if tr is None:
            continue
        data, bad = convert_plain(tr)
        extra_bad.update(bad)
        if bad:
            continue
        if e not in fields_cache:
            fields_cache[e] = ZF.table_text_fields(e)
        fi = fields_cache[e].get("/".join(str(x) for x in path))
        if fi is None:
            continue
        overrides.setdefault(e, {})[(path, row)] = data
        extra_added += 1
    print("extra translations added:", extra_added, "bad chars:", "".join(sorted(extra_bad))[:100])

    # recompute protected chars from rows still untranslated
    U2 = set()
    for e, path, row, text in extra_rows:
        if (path, row) in overrides.get(e, {}):
            continue
        U2.update(text)
    U = {c for c in U2 if printable(c)}
    remain = [(e, p, r, t) for e, p, r, t in extra_rows if (p, r) not in overrides.get(e, {})]
    print("remaining untranslated rows:", len(remain), "protected chars:", len(U))

    # entry1 path (0,5) contains DISPLAYED item/skill/UI names even when untranslated;
    # protect their original characters so carriers do not overwrite their glyphs.
    import re as _re
    _ph = _re.compile(r"予備|説明|攻撃タイプ|DLC|シナリオ|ゲームヘルプ|ステージ|タイプ|を表示|が入ります|テスト|パターン|モーション|ウェポン|予告|ダミー|素材|エフェクト|エモート|カット|ナレーション|ボイス|サウンド|ムービー|タイトル|テキスト|データ")
    path5_protect = set()
    path5_disp = 0
    for line in open(os.path.join(PROJ, "data", "text", "all_rows.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        if r["entry"] != 1 or tuple(r["path"]) != (0, 5):
            continue
        if (1, (0, 5), r["row"]) in ov4:
            continue
        txt = r.get("clean") or r.get("text") or ""
        if _ph.search(txt):
            continue
        path5_disp += 1
        path5_protect.update(txt)
    path5_protect = {c for c in path5_protect if printable(c)}
    print("path5 displayed-ish rows:", path5_disp, "protected chars:", len(path5_protect))
    for e, p, r, t in remain:
        print("  REMAIN", e, p, r, repr(t)[:80])

    # write provisional maps (normal text) to compute final charset
    def write_maps(encoding_assign=None):
        os.makedirs(OUT_MAPS, exist_ok=True)
        out_files = []
        for name, d in v4maps.items():
            e = d["entry"]
            new_ovs = []
            for o in d["overrides"]:
                key = (tuple(o["path"]), o["row"])
                txt = overrides.get(e, {}).get(key, o["text"])
                if encoding_assign:
                    txt = "".join(encoding_assign.get(c, c) for c in txt)
                new_ovs.append({"path": o["path"], "row": o["row"], "field": o["field"], "text": txt})
            # add rows that did not exist in v4 map (rare)
            known = {(tuple(o["path"]), o["row"]) for o in d["overrides"]}
            for (path, row), txt in overrides.get(e, {}).items():
                if (path, row) in known:
                    continue
                pkey = "/".join(str(x) for x in path)
                fi = fields_cache.get(e, {}).get(pkey)
                if fi is None:
                    continue
                if encoding_assign:
                    txt = "".join(encoding_assign.get(c, c) for c in txt)
                new_ovs.append({"path": list(path), "row": row, "field": fi, "text": txt})
            out = {"entry": e, "overrides": new_ovs}
            fp = os.path.join(OUT_MAPS, name)
            json.dump(out, open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            out_files.append(fp)
        return out_files

    write_maps()
    # final charset from written maps, but ignore entry1 path(0,0) (large-font path only)
    final_chars = set()
    for name, d in v4maps.items():
        e = d["entry"]
        for o in d["overrides"]:
            key = (tuple(o["path"]), o["row"])
            txt = overrides.get(e, {}).get(key, o["text"])
            if e == 1 and tuple(o["path"]) == (0, 0):
                continue
            final_chars.update(txt)
    final_chars = {c for c in final_chars if printable(c)}
    selected_used = final_chars & selected
    usedC = (final_chars & C) | U | path5_protect
    def carrier_ok(c):
        o = ord(c)
        return (0x4E00 <= o <= 0x9FFF) or (0x3040 <= o <= 0x30FF) or (0x3400 <= o <= 0x4DBF)

    free_slots = [{"glyph_index": i, "char": c, "rect": [float(x) for x in rects[i]]}
                  for i, c in enumerate(chars)
                  if c and c not in usedC and carrier_ok(c)
                  and float(rects[i][2]) >= 31 and float(rects[i][3]) >= 31]
    print(f"final chars={len(final_chars)} selected_used={len(selected_used)} usedC={len(usedC)} free_slots={len(free_slots)}")
    if len(free_slots) < len(selected_used):
        print("WARNING: not enough carrier slots; need", len(selected_used), "have", len(free_slots))

    # carrier assignment: prefer kana/rare slots
    def pref(s):
        kana = 0 if ("\u3040" <= s["char"] <= "\u30ff") else 1
        return (kana, s["glyph_index"])
    free_slots.sort(key=pref)
    assign = {}
    for ch, s in zip(sorted(selected_used), free_slots):
        assign[ch] = s
    print("carriers assigned:", len(assign))

    # write encoded maps
    write_maps(encoding_assign={ch: assign[ch]["char"] for ch in assign})
    print("wrote encoded patch maps to", OUT_MAPS)

    # paint atlas: carriers (new chars) + all C chars used in text (uniform Noto)
    d, data_off, w, h = fb.load_atlas_bytes()
    blob = d[data_off:data_off + w * h]
    font = ImageFont.truetype(FONT_PATH, FONT_SIZE)
    try:
        font.set_variation_by_name("Medium")
    except Exception:
        pass

    def render(ch):
        cell = 32
        img = Image.new("L", (cell * 2, cell * 2), 0)
        dr = ImageDraw.Draw(img)
        dr.text((cell // 2, cell // 2), ch, fill=255, font=font, anchor="mm")
        bb = img.getbbox()
        if not bb:
            return Image.new("L", (cell, cell), 0)
        g = img.crop(bb)
        out = Image.new("L", (cell, cell), 0)
        out.paste(g, (max(0, (cell - g.width) // 2), max(0, (cell - g.height) // 2)))
        return out

    items = []
    for ch, s in assign.items():
        u, v, rw, rh = [int(round(x)) for x in s["rect"]]
        items.append((u, v, render(ch).resize((rw, rh), Image.LANCZOS)))
    def is_cjk(c):
        o = ord(c)
        return 0x3400 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0x20000 <= o <= 0x2FFFF
    repaint_c = 0
    for c in sorted(final_chars & C):
        if not is_cjk(c) and not ("\u3040" <= c <= "\u30ff"):
            continue
        # slot of this char (first occurrence)
        gi = chars.index(c)
        u, v, rw, rh = [int(round(x)) for x in rects[gi]]
        items.append((u, v, render(c).resize((rw, rh), Image.LANCZOS)))
        repaint_c += 1
    blob = fb.paint_glyphs(blob, w, h, items)
    print("painted carriers:", len(assign), "existing glyphs:", repaint_c)
    payload = bytes(d[:data_off]) + blob + bytes(d[data_off + w * h:])
    open(os.path.join(OUTDIR, "atlas_v6.bin"), "wb").write(payload)
    print("atlas_v6 saved", len(payload))

    json.dump({"selected": sorted(selected), "selected_used": sorted(selected_used),
               "sub": sub, "assign": {ch: {"carrier": s["char"], "glyph_index": s["glyph_index"],
                                           "rect": s["rect"]} for ch, s in assign.items()},
               "final_chars": len(final_chars), "free_slots": len(free_slots),
               "repainted_c": repaint_c, "scopes": scopes, "natural_entries": len(natural)},
              open(os.path.join(OUTDIR, "font_plan_v6.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("plan saved")


if __name__ == "__main__":
    main()
