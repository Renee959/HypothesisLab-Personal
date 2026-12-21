"""Versioned experiments. Never send uploaded measurements to a model."""
import csv
import math
import zipfile
from io import BytesIO, StringIO
from pathlib import Path

MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 20000
MAX_COLUMNS = 24
ALIASES = {"单位编号": "unit_id", "样本编号": "unit_id", "组别": "arm", "重复编号": "replicate_id",
           "指标": "metric", "数值": "value", "状态": "status", "对照组": "A", "实验组": "B"}


def rows_from_file(name, raw):
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("文件为空或超过 4 MiB")
    suffix = Path(name).suffix.lower()
    if suffix == ".csv":
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("gb18030")
        yield from csv.reader(StringIO(text, newline=""), strict=True)
    elif suffix == ".xlsx":
        import openpyxl
        with zipfile.ZipFile(BytesIO(raw)) as z:
            if len(z.infolist()) > 500 or sum(i.file_size for i in z.infolist()) > 24000000:
                raise ValueError("工作簿解压后过大，请拆分文件")
        book = openpyxl.load_workbook(BytesIO(raw), read_only=True, data_only=False, keep_links=False)
        try:
            if len(book.worksheets) != 1:
                raise ValueError("请仅保留一张结果工作表")
            sheet = book.worksheets[0]
            sheet.reset_dimensions()
            for row in sheet.iter_rows():
                if any(cell.data_type in {"f", "e"} for cell in row):
                    raise ValueError("请将公式转换为数值并清除错误单元格")
                yield [cell.value for cell in row]
        finally:
            book.close()
    else:
        raise ValueError("只支持 CSV 和 XLSX")


def parse(name, raw):
    try:
        rows = rows_from_file(name, raw)
        columns = [str(c or "").strip() for c in next(rows)]
        columns = [ALIASES.get(c, c) for c in columns]
        if not columns or len(columns) > MAX_COLUMNS or "" in columns or len(set(columns)) != len(columns):
            raise ValueError("列名为空、重复或列数超过 24")
        wide = {"unit_id", "A", "B"} <= set(columns)
        if not wide and not {"unit_id", "arm", "value"} <= set(columns):
            raise ValueError("需要 unit_id,arm,value 或 unit_id,A,B 三列")
        if wide and ("value" in columns or "arm" in columns):
            raise ValueError("请只使用一种表格格式")
        records = []
        for n, row in enumerate(rows, 2):
            if n > MAX_ROWS + 1:
                raise ValueError("超过 20000 行，请拆分文件")
            cells = [str(v).strip() if v is not None else "" for v in row]
            if not any(cells):
                continue
            if len(cells) != len(columns) or any(len(v) > 240 or "\0" in v for v in cells):
                raise ValueError(f"第 {n} 行列数或内容异常")
            r = dict(zip(columns, cells))
            unit, rep = r["unit_id"], r.get("replicate_id", "1")
            metric, status = r.get("metric", "结果"), r.get("status", "ok").lower()
            if not unit or not rep or not metric or status not in {"ok", "failed"}:
                raise ValueError(f"第 {n} 行编号、指标不能为空，状态限 ok 或 failed")
            for arm in ("A", "B") if wide else [r["arm"].upper()]:
                if arm not in {"A", "B"}:
                    raise ValueError(f"第 {n} 行组别必须是 A 或 B")
                val = None
                if status == "ok":
                    try:
                        val = float(r[arm if wide else "value"])
                    except ValueError:
                        raise ValueError(f"第 {n} 行数值为空或无法解析") from None
                    if not math.isfinite(val) or abs(val) > 1e50:
                        raise ValueError(f"第 {n} 行数值超限")
                records.append(dict(unit=unit, rep=rep, metric=metric, arm=arm, status=status, value=val))
        if not records:
            raise ValueError("没有实验观测")
        if len({r["metric"] for r in records}) > 30:
            raise ValueError("指标过多，请拆成多个文件")
        return records
    except (UnicodeError, csv.Error, zipfile.BadZipFile, KeyError, StopIteration, OSError):
        raise ValueError("文件内容无法解析，请检查编码、格式与工作表") from None


def describe(x):
    import numpy as np
    return {"n": len(x), "mean": float(x.mean()), "std": float(x.std(ddof=1)) if len(x)>1 else None,
            "q25": float(np.quantile(x, .25)), "median": float(np.median(x)), "q75": float(np.quantile(x, .75))}


def compute(records, metric, design, direction, kind, failures):
    import numpy as np
    import pandas as pd
    import scipy
    from scipy import stats
    frame = pd.DataFrame(r for r in records if r["metric"] == metric)
    if frame.empty:
        raise ValueError("请选择文件中的一个指标")
    duplicate = frame.duplicated(["unit", "rep", "arm"])
    if duplicate.any():
        raise ValueError("单位、组别和重复编号不能重复。请检查 " + str(frame.loc[duplicate, "unit"].iloc[0]))
    failed = frame.status.eq("failed")
    if failed.any() and failures == "reject":
        raise ValueError(f"含 {int(failed.sum())} 条失败记录。请确认计分规则")
    if failed.any():
        frame.loc[failed, "value"] = 0
    if not np.isfinite(frame.value.to_numpy(dtype=float)).all():
        raise ValueError("数值中包含缺失或无穷值")
    if kind == "proportion" and not frame.value.between(0, 1).all():
        raise ValueError("比例指标限 0 到 1，请转换百分数")
    if kind == "binary" and (not frame.value.isin([0, 1]).all() or frame.duplicated(["unit", "arm"]).any()):
        raise ValueError("二分类要求每个单位每组只有一条 0 或 1")
    if set(frame.arm) != {"A", "B"}:
        raise ValueError("请提供 A、B 两组观测")
    paired = design == "paired"
    if paired:
        keys = ["unit", "rep"]
        match = frame[frame.arm=="A"][keys].merge(frame[frame.arm=="B"][keys], on=keys,
                                                    how="outer", indicator=True, validate="one_to_one")
        absent = match[match["_merge"]!="both"]
        if not absent.empty:
            raise ValueError(f"有 {len(absent)} 条记录未配对，请检查单位 {absent.iloc[0]['unit']} 等")
    elif frame.groupby("unit").arm.nunique().max() > 1:
        raise ValueError("独立组不能共用单位编号，请检查分组或选择配对设计")
    unit = frame.groupby(["arm", "unit"], sort=True).value.mean()
    a, b = (unit.loc[arm].to_numpy(dtype=float) for arm in ("A","B"))
    delta = float(b.mean()-a.mean())
    result = dict(metric=metric, design=design, direction=direction, kind=kind, failures=failures,
                  observed=len(frame), failed=int(failed.sum()), A=describe(a), B=describe(b),
                  delta=delta, points=100*delta if kind!="continuous" else None,
                  relative=delta/float(a.mean()) if a.mean()!=0 and math.isfinite(delta/float(a.mean())) else None,
                  test=None, p=None, ci=None, seed=42, resamples=0, trend="持平" if delta==0 else
                  ("符合预期方向" if (direction=="up")==(delta>0) else "与预期方向相反"),
                  software=dict(pandas=pd.__version__, numpy=np.__version__, scipy=scipy.__version__),
                  samples={arm:x[:500].tolist() for arm,x in (("A",a),("B",b))})
    if min(len(a),len(b)) < 5:
        result["limit"] = "每组不足 5 个独立单位，仅展示描述统计。"
        return result
    result["limit"] = "探索性分析，按独立单位等权。未校正多重比较，需人工复核设计和假设。"
    if kind=="binary":
        if paired:
            wins, losses = int((b>a).sum()), int((b<a).sum())
            result.update(test="McNemar 精确检验", p=float(stats.binomtest(wins,wins+losses).pvalue)
                          if wins+losses else 1.0)
        else:
            table=[[int(x.sum()),len(x)-int(x.sum())] for x in (a,b)]
            result.update(test="Fisher 精确检验",p=float(stats.fisher_exact(table).pvalue))
    elif (np.ptp(b-a) > 1e-12 * max(abs(delta),1e-100) if paired else np.ptp(a)>0 or np.ptp(b)>0):
        test = stats.ttest_rel(b,a) if paired else stats.ttest_ind(b,a,equal_var=False)
        if math.isfinite(test.pvalue):
            result.update(test="配对 t 检验" if paired else "Welch t 检验", p=float(test.pvalue))
    else:
        result["limit"] += " 差值或两组均无变异，未执行 t 检验。"
    def effect(x,y,axis=-1):
        return np.mean(y,axis=axis)-np.mean(x,axis=axis)
    ci = stats.bootstrap((a,b),effect,paired=paired,vectorized=True,method="percentile",
                         n_resamples=2000, batch=32, confidence_level=.95, rng=np.random.default_rng(42))
    result.update(ci=[float(ci.confidence_interval.low),float(ci.confidence_interval.high)],resamples=2000)
    return result
