import {
  BackToTop,
  Button,
  Callout,
  CodeBlock,
  Floating,
  Metrics,
  Page,
  Section,
  Select,
  Text,
  useCallback,
  useGrokTheme,
  useMemo,
  useState,
  type CSSProperties,
  type ChangeEvent,
} from "grok/canvas";

type Qa = { z: string; e: string; r: number; o: string };
type Alt = { u: string; z: string; n: string; s: string; e: string; st: string; note: string };
type PickItem = { u: string; why: string; tags: string[]; alts: Alt[] };

type Ev = {
  i: number;
  n: string;
  z: string;
  u: string;
  d: string;
  w: string;
  s: string;
  e: string;
  nx: number;
  g: string;
  f: string[];
  fd: string;
  v: string;
  tr: string;
  st: string;
  sd: string;
  ph: string;
  c: number;
  ji: string;
  ag: string;
  sk: string[];
  sh: string;
  rc: string;
  qa: Qa[];
  wy: string;
  rs: number;
  nw: number;
  dr: string;
  tg: string[];
  tm: number;
  cc?: string;
  ct?: string;
  cp?: string;
  cm?: string;
  co?: string;
};

type DayGroup = { d: string; label: string; events: Ev[] };
type Mark = "want" | "no" | "";

const EVENTS: Ev[] = __EVENTS__;
const PICKS: PickItem[] = __PICKS__;
const MORE: string[] = __MORE__;

const STATES = ["免费直接报", "免费需审核", "收费", "需解锁码", "已满可候补", "已满"];
const FORMS = ["讲座/分享", "圆桌", "Demo 展示", "社交酒会", "社交聚会", "晚宴", "工作坊", "黑客松/比赛", "线上"];
const ALL_STATE = "全部状态";
const ALL_FORM = "全部形式";
const ALL_STAR = "全部匹配度";
const STAR_OPTIONS = [ALL_STAR, "★★★★★ 仅 5 星", "★★★★☆ 4 星及以上", "★★★☆☆ 3 星及以上", "★★☆☆☆ 2 星及以上"];
const SORT_TIME = "按开始时间";
const SORT_STAR = "按匹配度（高→低）";
const SORTS = [SORT_TIME, SORT_STAR];
const NEW_OPTIONS = ["全部活动", "仅看新增"];
const TODAY = "2000-01-01";

function starMin(label: string): number {
  if (label === STAR_OPTIONS[1]) return 5;
  if (label === STAR_OPTIONS[2]) return 4;
  if (label === STAR_OPTIONS[3]) return 3;
  if (label === STAR_OPTIONS[4]) return 2;
  return 0;
}

function stars(n: number): string {
  return "★".repeat(n) + "☆".repeat(5 - n);
}

function dayLabel(iso: string): string {
  return `${Number(iso.slice(5, 7))}月${Number(iso.slice(8, 10))}日`;
}

function rangeText(ev: Ev): string {
  return `${ev.s}–${ev.nx ? "次日 " : ""}${ev.e}`;
}

function whenText(ev: Ev): string {
  return `${dayLabel(ev.d)} ${ev.w}  ${rangeText(ev)}`;
}

function stateBadge(s: string): string {
  if (s === "免费直接报") return "免费直报";
  if (s === "免费需审核") return "需审核";
  return s;
}

function stateColor(
  theme: { text: { success: string; accent: string; warning: string; danger: string; secondary: string } },
  s: string,
): string {
  if (s === "免费直接报") return theme.text.success;
  if (s === "免费需审核" || s === "需解锁码") return theme.text.accent;
  if (s === "已满可候补") return theme.text.warning;
  if (s === "已满") return theme.text.danger;
  return theme.text.secondary;
}

function count(arr: Ev[], s: string): number {
  return arr.filter((ev) => ev.st === s).length;
}

function copyEvents(events: Ev[]): string {
  return events.map((ev) => `${ev.z}（${ev.n}）\n${whenText(ev)}\nhttps://luma.com/${ev.u}`).join("\n\n");
}

function copyBody(selected: Record<string, boolean>): string {
  return copyEvents(EVENTS.filter((ev) => selected[ev.u]));
}

function copyFeedback(marks: Record<string, Mark>): string {
  const want = EVENTS.filter((ev) => marks[ev.u] === "want");
  const no = EVENTS.filter((ev) => marks[ev.u] === "no");
  const parts: string[] = [];
  parts.push(`想去（${want.length}）`);
  parts.push(want.length ? copyEvents(want) : "（还没有）");
  parts.push("");
  parts.push(`不感兴趣（${no.length}）`);
  parts.push(no.length ? copyEvents(no) : "（还没有）");
  return parts.join("\n");
}

function EventCard(props: {
  event: Ev;
  selected: boolean;
  open: boolean;
  mark: Mark;
  large?: boolean;
  extra?: string;
  alts?: Alt[];
  onToggle: (u: string) => void;
  onOpen: (u: string) => void;
  onMark: (u: string, m: Mark) => void;
}) {
  const theme = useGrokTheme();
  const ev = props.event;
  const card: CSSProperties = {
    display: "flex",
    flexDirection: "column",
    gap: 10,
    padding: props.large ? 24 : 20,
    border: `1px solid ${props.selected ? theme.border.strong : theme.border.default}`,
    borderRadius: 16,
    background: theme.bg.elevated,
    minWidth: 0,
  };
  const row: CSSProperties = {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: 8,
  };
  const time: CSSProperties = { ...theme.font.label, color: theme.text.secondary };
  const star: CSSProperties = { ...theme.font.label, color: theme.text.primary, letterSpacing: 1, whiteSpace: "normal" };
  const title: CSSProperties = {
    ...(props.large ? theme.font.heading3 : theme.font.body1),
    fontWeight: theme.weight.medium,
    color: theme.text.accent,
    textDecoration: "underline",
  };
  const en: CSSProperties = { ...theme.font.caption, color: theme.text.tertiary, marginTop: 4 };
  const chips: CSSProperties = { display: "flex", flexWrap: "wrap", gap: 6 };
  const chip: CSSProperties = {
    ...theme.font.label,
    color: theme.text.secondary,
    background: theme.fill.secondary,
    padding: "2px 8px",
    borderRadius: 8,
  };
  const stateChip: CSSProperties = { ...chip, color: stateColor(theme, ev.st), fontWeight: theme.weight.medium };
  const compChip: CSSProperties = { ...chip, color: theme.text.accent, fontWeight: theme.weight.medium };
  const fact: CSSProperties = { ...theme.font.table, color: theme.text.primary };
  const k: CSSProperties = { color: theme.text.tertiary, marginRight: 6 };
  const reason: CSSProperties = { ...theme.font.table, color: theme.text.secondary };
  const linkBtn: CSSProperties = {
    alignSelf: "flex-start",
    marginTop: 2,
    padding: 0,
    border: "none",
    background: "none",
    color: theme.text.accent,
    cursor: "pointer",
    font: "inherit",
  };
  const detail: CSSProperties = {
    display: "grid",
    gap: 12,
    paddingTop: 8,
    borderTop: `1px solid ${theme.border.subtle}`,
  };
  const ph: CSSProperties = {
    ...theme.font.label,
    color: theme.text.secondary,
    fontWeight: theme.weight.medium,
    marginBottom: 4,
  };
  const body: CSSProperties = { ...theme.font.table, color: theme.text.primary };
  const small: CSSProperties = { ...theme.font.caption, color: theme.text.tertiary, marginTop: 4 };
  const ul: CSSProperties = { margin: "4px 0 0", paddingLeft: 18 };
  const markRow: CSSProperties = { display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" };
  const whyText = props.extra || ev.wy;
  return (
    <div style={card}>
      <div style={row}>
        <label style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8, minWidth: 0 }}>
          <input
            type="checkbox"
            checked={props.selected}
            onChange={() => props.onToggle(ev.u)}
            aria-label={"选择 " + ev.z}
          />
          <span style={time}>{whenText(ev)}</span>
          {ev.nw ? <span style={compChip}>新增</span> : null}
        </label>
        <div style={star} aria-label={"匹配度 " + String(ev.rs) + " 星"}>
          匹配度 {stars(ev.rs)}
        </div>
      </div>
      <div>
        <a href={"https://luma.com/" + ev.u} target="_blank" rel="noreferrer" style={title}>
          {ev.z}
        </a>
        <div style={en}>{ev.n}</div>
      </div>
      <div style={chips}>
        {ev.tg.map((x) => (
          <span key={x} style={compChip}>
            {x}
          </span>
        ))}
        {ev.f.map((x) => (
          <span key={x} style={chip}>
            {x}
          </span>
        ))}
        <span style={stateChip}>{stateBadge(ev.st)}</span>
        {ev.c ? <span style={compChip}>比赛</span> : null}
      </div>
      {ev.sd ? <div style={small}>{ev.sd}</div> : null}
      {ev.dr ? <div style={small}>注意：{ev.dr}</div> : null}
      <div style={fact}>
        <div>
          <span style={k}>场地</span>
          {ev.v}
        </div>
        <div>
          <span style={k}>交通</span>
          {ev.tr}
        </div>
        <div>
          <span style={k}>餐饮</span>
          {ev.fd}
        </div>
        <div>
          <span style={k}>嘉宾</span>
          {ev.g}
        </div>
      </div>
      <div style={reason}>
        <span style={k}>推荐</span>
        {whyText}
      </div>
      {props.alts && props.alts.length > 0 ? (
        <div style={body}>
          <div style={ph}>同时段备选</div>
          <ul style={ul}>
            {props.alts.map((a) => (
              <li key={a.u} style={{ marginBottom: 6 }}>
                <a href={"https://luma.com/" + a.u} target="_blank" rel="noreferrer" style={{ color: theme.text.accent, textDecoration: "underline" }}>
                  {a.z}
                </a>
                <span style={small}>
                  {" "}
                  {a.s}–{a.e}　{stateBadge(a.st)}
                </span>
                <div style={small}>{a.note}</div>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <div style={markRow}>
        <Button label={props.mark === "want" ? "已标想去" : "想去"} onClick={() => props.onMark(ev.u, props.mark === "want" ? "" : "want")} variant={props.mark === "want" ? "primary" : undefined} />
        <Button label={props.mark === "no" ? "已标不感兴趣" : "不感兴趣"} onClick={() => props.onMark(ev.u, props.mark === "no" ? "" : "no")} />
        <button type="button" style={linkBtn} onClick={() => props.onOpen(ev.u)}>
          {props.open ? "收起详情" : "展开详情"}
        </button>
      </div>
      {props.open ? (
        <div style={detail}>
          <div>
            <div style={ph}>详细介绍</div>
            <div style={body}>{ev.ji}</div>
          </div>
          <div>
            <div style={ph}>议程</div>
            <div style={body}>{ev.ag}</div>
          </div>
          <div>
            <div style={ph}>嘉宾背景</div>
            <ul style={ul}>
              {ev.sk.map((t, i) => (
                <li key={i} style={{ marginBottom: 4 }}>
                  {t}
                </li>
              ))}
            </ul>
          </div>
          <div>
            <div style={ph}>主办方与赞助商</div>
            <div style={body}>{ev.sh}</div>
          </div>
          <div>
            <div style={ph}>人数与适合人群</div>
            <div style={body}>{ev.rc}</div>
          </div>
          <div>
            <div style={ph}>报名问卷（姓名、邮箱为 Luma 默认项，未列出）</div>
            {ev.qa.length === 0 ? (
              <div style={body}>无额外问题{ev.ph ? `；${ev.ph}` : ""}</div>
            ) : (
              <ul style={ul}>
                {ev.qa.map((q, i) => (
                  <li key={i} style={{ marginBottom: 4 }}>
                    {q.z}
                    {q.r ? "（必填）" : "（选填）"}
                    <div style={small}>
                      {q.e}
                      {q.o ? `｜选项：${q.o}` : ""}
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {ev.qa.length > 0 && ev.ph ? <div style={small}>{ev.ph}</div> : null}
          </div>
          {ev.c ? (
            <div>
              <div style={ph}>比赛信息</div>
              <div style={body}>
                <div>
                  <span style={k}>比赛内容</span>
                  {ev.cc}
                </div>
                <div>
                  <span style={k}>主题/赛道</span>
                  {ev.ct}
                </div>
                <div>
                  <span style={k}>奖品</span>
                  {ev.cp}
                </div>
                <div>
                  <span style={k}>奖金</span>
                  {ev.cm}
                </div>
                <div>
                  <span style={k}>福利</span>
                  {ev.co}
                </div>
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export default function App() {
  const dates = useMemo(() => {
    const seen: Record<string, boolean> = {};
    const out: { value: string; label: string }[] = [];
    for (const ev of EVENTS) {
      if (!seen[ev.d]) {
        seen[ev.d] = true;
        out.push({ value: ev.d, label: `${dayLabel(ev.d)} ${ev.w}` });
      }
    }
    return out;
  }, []);
  const first = dates[0].value;
  const last = dates[dates.length - 1].value;
  const defaultFrom = dates.some((x) => x.value === TODAY) ? TODAY : first;
  const theme = useGrokTheme();
  const byU = useMemo(() => {
    const m: Record<string, Ev> = {};
    for (const ev of EVENTS) m[ev.u] = ev;
    return m;
  }, []);
  const pickEvents = useMemo(() => PICKS.map((p) => byU[p.u]).filter(Boolean), [byU]);
  const moreEvents = useMemo(() => {
    const rows = MORE.map((u) => byU[u]).filter(Boolean);
    return rows.slice().sort((a, b) => (a.d !== b.d ? (a.d < b.d ? -1 : 1) : a.s < b.s ? -1 : 1));
  }, [byU]);

  const [fromD, setFromD] = useState(defaultFrom);
  const [toD, setToD] = useState(last);
  const [form, setForm] = useState(ALL_FORM);
  const [state, setState] = useState(ALL_STATE);
  const [star, setStar] = useState(ALL_STAR);
  const [sort, setSort] = useState(SORT_TIME);
  const [onlyNew, setOnlyNew] = useState(NEW_OPTIONS[0]);
  const [selected, setSelected] = useState<Record<string, boolean>>({});
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [marks, setMarks] = useState<Record<string, Mark>>({});
  const [snippet, setSnippet] = useState("");

  const visible = useMemo(() => {
    const a = fromD <= toD ? fromD : toD;
    const b = fromD <= toD ? toD : fromD;
    const m = starMin(star);
    const rows = EVENTS.filter((ev) => {
      if (ev.d < a || ev.d > b) return false;
      if (form !== ALL_FORM && ev.f.indexOf(form) < 0) return false;
      if (state !== ALL_STATE && ev.st !== state) return false;
      if (ev.rs < m) return false;
      if (onlyNew !== NEW_OPTIONS[0] && ev.nw !== 1) return false;
      return true;
    });
    if (sort === SORT_STAR) {
      return rows.slice().sort((x, y) => (y.rs !== x.rs ? y.rs - x.rs : x.i - y.i));
    }
    return rows;
  }, [fromD, toD, form, state, star, sort, onlyNew]);

  const groups = useMemo(() => {
    const out: DayGroup[] = [];
    const index: Record<string, DayGroup> = {};
    for (const ev of visible) {
      let g = index[ev.d];
      if (!g) {
        g = { d: ev.d, label: `${dayLabel(ev.d)} ${ev.w}`, events: [] };
        index[ev.d] = g;
        out.push(g);
      }
      g.events.push(ev);
    }
    return out;
  }, [visible]);

  const selectedCount = useMemo(() => {
    let n = 0;
    for (const k in selected) if (selected[k]) n += 1;
    return n;
  }, [selected]);
  const wantCount = useMemo(() => EVENTS.filter((ev) => marks[ev.u] === "want").length, [marks]);
  const noCount = useMemo(() => EVENTS.filter((ev) => marks[ev.u] === "no").length, [marks]);
  const allOn = visible.length > 0 && visible.every((ev) => selected[ev.u]);
  const canConsider = EVENTS.filter((ev) => ev.d >= TODAY && ev.rs >= 2).length;

  const toggle = useCallback((u: string) => {
    setSelected((p) => ({ ...p, [u]: !p[u] }));
  }, []);
  const toggleAll = useCallback(
    (_ev: ChangeEvent<HTMLInputElement>) => {
      setSelected((p) => {
        const next = { ...p };
        const on = visible.length > 0 && visible.every((ev) => p[ev.u]);
        for (const ev of visible) {
          if (on) delete next[ev.u];
          else next[ev.u] = true;
        }
        return next;
      });
    },
    [visible],
  );
  const selectDay = useCallback((events: Ev[], on: boolean) => {
    setSelected((p) => {
      const next = { ...p };
      for (const ev of events) {
        if (on) delete next[ev.u];
        else next[ev.u] = true;
      }
      return next;
    });
  }, []);
  const toggleOpen = useCallback((u: string) => {
    setOpen((p) => ({ ...p, [u]: !p[u] }));
  }, []);
  const onMark = useCallback((u: string, m: Mark) => {
    setMarks((p) => ({ ...p, [u]: m }));
  }, []);
  const openAll = useCallback(() => {
    const next: Record<string, boolean> = {};
    for (const ev of visible) next[ev.u] = true;
    setOpen(next);
  }, [visible]);
  const closeAll = useCallback(() => {
    setOpen({});
  }, []);
  const clearSel = useCallback(() => {
    setSelected({});
    setSnippet("");
  }, []);
  const reset = useCallback(() => {
    setFromD(defaultFrom);
    setToD(last);
    setForm(ALL_FORM);
    setState(ALL_STATE);
    setStar(ALL_STAR);
    setSort(SORT_TIME);
    setOnlyNew(NEW_OPTIONS[0]);
  }, [defaultFrom, last]);
  const copySel = useCallback(() => {
    const text = copyBody(selected);
    if (!text) return;
    setSnippet(text);
    const clip = navigator.clipboard;
    if (clip && clip.writeText) void clip.writeText(text);
  }, [selected]);
  const copyFb = useCallback(() => {
    const text = copyFeedback(marks);
    setSnippet(text);
    const clip = navigator.clipboard;
    if (clip && clip.writeText) void clip.writeText(text);
  }, [marks]);

  const formOptions = [ALL_FORM, ...FORMS];
  const stateOptions = [ALL_STATE, ...STATES];
  const grid: CSSProperties = {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 340px), 1fr))",
    gap: 16,
    alignItems: "start",
    width: "100%",
  };
  const bigGrid: CSSProperties = {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 480px), 1fr))",
    gap: 20,
    alignItems: "start",
    width: "100%",
  };
  const filters: CSSProperties = {
    display: "flex",
    flexWrap: "wrap",
    gap: 12,
    alignItems: "flex-end",
  };
  const dayCount: CSSProperties = { ...theme.font.caption, color: theme.text.tertiary };

  const cardProps = (ev: Ev, extra?: string, alts?: Alt[], large?: boolean) => ({
    event: ev,
    selected: !!selected[ev.u],
    open: !!open[ev.u],
    mark: (marks[ev.u] || "") as Mark,
    large: !!large,
    extra,
    alts,
    onToggle: toggle,
    onOpen: toggleOpen,
    onMark,
  });

  return (
    <Page
      title="伦敦 AI 活动 · 未来两周（2000-01-01）"
      summary="按你设定的偏好，从 0 场里选出精选和值得考虑的活动。勾选或点想去 / 不感兴趣，把名单复制后发回给我。本页只读，不会报名，也不收集个人信息。"
      width="full"
      lang="zh-Hans"
      sources={["https://luma.com"]}
    >
      <Text>
        你的偏好：认识创始人和创业者；动手的 AI 技术内容；有奖金的黑客松。你不是学生；从 Central London 出发，公共交通不超过 60 分钟；任何时间都行；每晚精选 5 场，时间互不重叠。下面的精选和匹配度是 Kimi 的判断，不是主办方评价，也不保证一定能获批。
      </Text>
      <Metrics
        metrics={[
          { value: String(EVENTS.length), label: "活动总数" },
          { value: String(pickEvents.length), label: "今晚精选" },
          { value: String(moreEvents.length), label: "其他值得考虑" },
          { value: String(canConsider), label: "今晚起可考虑" },
        ]}
      />
      <Callout tone="info" lead="口径">
        时间均为 Europe/London。不符合你设定的排除规则的场次（如受众受限、邀请制、已满、收费、需解锁码或路程过远）不进精选，全部活动里仍保留这些场次，供你自己看。
      </Callout>
      <Section heading="今晚精选">
        <Text>未来两周里最值得去的场次，时间互不重叠。若有同日更强或也很接近的场次，写在卡片里的「同时段备选」下。</Text>
        <div style={bigGrid}>
          {PICKS.map((p) => {
            const ev = byU[p.u];
            if (!ev) return null;
            return <EventCard key={ev.u} {...cardProps(ev, p.why, p.alts, true)} />;
          })}
        </div>
      </Section>
      <Section heading="其他值得考虑" collapsible defaultOpen={false}>
        <Text>另外也值得看的场次，按日期排列。</Text>
        <div style={grid}>
          {moreEvents.map((ev) => (
            <EventCard key={ev.u} {...cardProps(ev)} />
          ))}
        </div>
      </Section>
      <Section heading="全部活动" collapsible defaultOpen={false}>
        <div style={filters}>
          <Select label="开始日期" options={dates} value={fromD} onChange={setFromD} />
          <Select label="结束日期" options={dates} value={toD} onChange={setToD} />
          <Select label="活动形式" options={formOptions} value={form} onChange={setForm} />
          <Select label="报名状态" options={stateOptions} value={state} onChange={setState} />
          <Select label="匹配度" options={STAR_OPTIONS} value={star} onChange={setStar} />
          <Select label="排序" options={SORTS} value={sort} onChange={setSort} />
          <Select label="新增" options={NEW_OPTIONS} value={onlyNew} onChange={setOnlyNew} />
          <Button label="重置筛选" onClick={reset} />
          <Button label="展开全部详情" onClick={openAll} />
          <Button label="收起全部" onClick={closeAll} />
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 12 }}>
          <label style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
            <input type="checkbox" checked={allOn} onChange={toggleAll} aria-label="全选当前列表" />
            全选当前列表
          </label>
          <Text>{`当前显示 ${visible.length} 场，已选 ${selectedCount} 场，想去 ${wantCount} 场，不感兴趣 ${noCount} 场。`}</Text>
        </div>
        {groups.map((g) => {
          const dayOn = g.events.length > 0 && g.events.every((ev) => selected[ev.u]);
          return (
            <Section
              key={g.d}
              heading={g.label}
              actions={
                <Button label={dayOn ? "取消当日" : "全选当日"} onClick={() => selectDay(g.events, dayOn)} />
              }
            >
              <div style={dayCount}>{`${g.events.length} 场`}</div>
              <div style={grid}>
                {g.events.map((ev) => (
                  <EventCard key={ev.u} {...cardProps(ev)} />
                ))}
              </div>
            </Section>
          );
        })}
        {snippet ? <CodeBlock maxHeight={280}>{snippet}</CodeBlock> : null}
      </Section>
      <Floating edge="bottom" bar>
        <Button label="清除已选" onClick={clearSel} />
        <Button label="复制已选" onClick={copySel} disabled={selectedCount === 0} />
        <Button label="复制我的反馈" variant="primary" onClick={copyFb} disabled={wantCount + noCount === 0} />
      </Floating>
      <BackToTop />
    </Page>
  );
}
