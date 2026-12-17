/** 与后端的契约。业务页面只认这里的类型，不直接碰 fetch。 */
import { flushEvents, startAction, startVisit } from './telemetry';

export type Bucket = 'tonight' | 'tomorrow';

export type Course = {
  id: string;
  uploaded?: boolean;
  materialSection?: boolean;
  title: string;
  course: string;
  goal: string;
  major: string;
  level: string;
  prepared: boolean;
};
export type Courses = {
  currentId: string;
  major: string;
  level: string;
  items: Course[];
  catalog: { track: string; course: string; prerequisites: string[]; chapters: string[] }[];
};
type CourseFields = Omit<Course, 'id' | 'prepared' | 'uploaded' | 'materialSection'>;
type CourseSelection = { id: string } | CourseFields;

export type Overview = {
  learner: { name: string; stage: string; major: string; daysThisWeek: number; hoursThisWeek: number };
  current: {
    lessonId: string;
    title: string;
    author: string;
    domain: string;
    goal: string;
    progressPct: number;
    lastSegment: string;
    lastSeenLabel: string;
    cover?: string;
  };
  today: {
    id: string; title: string; minutes: number; done: boolean; bucket: Bucket;
    lessonId?: string; reason?: string; kind?: SemesterSession['kind'];
  }[];
  recent: {
    id: string;
    title: string;
    subtitle: string;
    status: 'done' | 'doing';
    progressPct?: number;
    detail?: string;
  }[];
  stats: { weekDone: number; weekTarget: number };
  appointment: { id: string; lessonId?: string; at: string; label: string; state: string } | null;
};

export type Op =
  | { kind: 'add'; element: BoardElement; at: number }
  | { kind: 'remove'; id: string; at: number }
  | { kind: 'clear'; at: number }
  | { kind: 'pointer'; bbox: Rect; at: number; ms?: number };

export type Rect = { x: number; y: number; w: number; h: number };

export type BoardElement = {
  id: string;
  type: 'text' | 'line' | 'polyline' | 'polygon' | 'circle' | 'arrow' | 'annotate';
  render: {
    points?: [number, number][];
    x?: number;
    y?: number;
    text?: string;
    size?: number;
    cx?: number;
    cy?: number;
    r?: number;
    rx?: number;
    ry?: number;
    style?: 'circle' | 'underline' | 'highlight';
  };
  bbox: Rect;
  color?: string;
  width?: number;
  seed: number;
};

/** 一段讲授：DOT 说完这句话，同时（或其中）落下这几笔 */
export type SpeechMark = { text:string; startMs:number; endMs:number };
export type SpeechTrack = {
  audioUrl: string;
  audioMs: number;
  speechMarks?: SpeechMark[];
  speechMarksUrl?: string | null;
};

export type Segment = SpeechTrack & {
  id: string;
  /** 段落讲稿的版本，缺省或空串表示原讲稿。 */
  scriptKey?: string;
  /** 这一段在讲什么，用于课位显示与"接着讲" */
  label: string;
  narration: string;
  ops: Op[];
  /** 这一段讲完，板上的完整元素（刷新恢复用） */
  boardAfter: BoardElement[];
};

export type Verse = { text: string; title: string; author: string };

type PracticeDetails = {
  answer?: string;
  verse?: Verse;
  criteria?: { label: string; met: boolean; comment: string; evidence?: string }[];
};

export type Lesson = {
  studyGuide?: {
    minutes: number | null;
    check: string | null;
    recap: { title: string; prompt: string; answer: string; explain: string; at: string } | null;
  } | null;
  id: string;
  sourceNote?: string;
  localVoice?: boolean;
  round: number;
  topicTitle: string;
  feedback: string;
  preparation?: 'standard' | 'model' | 'local';
  title: string;
  author: string;
  dynasty: string;
  goal: string;
  boardSize: { w: number; h: number };
  segments: Segment[];
  /** 课上要问的那道题（不原样重复课堂例句） */
  practice: {
    id: string;
    format?: 'choice' | 'open';
    revise?: boolean;
    verse?: Verse;
    source?: 'model' | 'local';
    prompt: string;
    hint: string;
    hintUsed?: boolean;
    options: { id: string; text: string }[];
  };
  /** 课件资料（DOT 按需取用） */
  materials: { id: string; title: string; kind: string; meta: string; url?: string; source?: string }[];
  /** 上次停在哪，以及这题是不是已经提交过 */
  position?: Position;
  submitted?: Submission | null;
  followUp: FollowUp | null;
};

export type Position = {
  segmentIndex: number;
  segmentId: string;
  scriptKey?: string;
  elapsedMs: number;
  done: boolean;
  updatedAt: string | null;
  updatedMs: number;
};

export type Submission = PracticeDetails & {
  id: string;
  optionId: string;
  correct: boolean;
  usedHint: boolean;
  at: string;
  explain: string;
};

export type RecordedAnswer = Submission & {practiceId: string; title: string; prompt: string};

export type LearningProgress = {
  lessonId: string;
  updatedAt: string;
  finished: boolean;
  attempts: number;
  independent: number;
  hints: number;
  misses: { label: string; count: number }[];
  assessment: {
    level: 'support' | 'pending' | 'review' | 'mastered';
    focus: string;
    feedback: string;
    at: string;
    newRound: boolean;
    next: 'transfer' | 'reinforce' | null;
    reviewId: string | null;
  } | null;
  upcoming: { at: string; kind: 'learn' | 'review' | 'catchup'; reason: string } | null;
};

export type FollowUp = {
  kind: 'transfer' | 'reinforce';
  practice: Lesson['practice'];
  submitted: RecordedAnswer | null;
};

export type AskTurn = SpeechTrack & {
  question: string;
  answer: string;
  /** 回答时在板上补的图形（对比"到/过/绿"这类） */
  ops: Op[];
  /** 回答完从哪一段续上 */
  resumeSegmentId: string;
  /** 这次回答引用的资料段落，可点开核对 */
  citations: { resourceId: string; chunkId: string; title: string; text: string; ord?: number }[];
  /** 真实模型 or 本地编排（必须如实标注） */
  source: 'model' | 'local';
};

export type PracticeResult = PracticeDetails & {
  feedback: string;
  followUp: FollowUp | null;
  ok: boolean;
  optionId: string;
  correct?: boolean;
  /** 带提示做对 / 独立做对 —— 证据强度不同 */
  assisted: boolean;
  message: string;
  explain?: string;
  /** 提交后我的学习里的可见变化 */
  evidence: { submissionId: string; attempts: number; firstTry: boolean; at: string };
};

export type LearnPage = {
  lessonId: string;
  title: string;
  practiceId: string;
  topicTitle: string;
  feedback: string;
  history: RecordedAnswer[];
  submission: RecordedAnswer | null;
  followUp: FollowUp | null;
  path: { id: string; title: string; state: 'done' | 'active' | 'todo'; note: string }[];
  records: {
    id: string;
    lessonId: string;
    title: string;
    subtitle: string;
    status: 'done' | 'doing';
    when: string;
    action: '复习' | '继续学习';
  }[];
  schedule: { id: string; title: string; when: string }[];
  review: { id: string; title: string; subtitle: string }[];
  evidence: {
    submissions: number;
    correct: number;
    firstTry: number;
    assisted: number;
    lastAt: string | null;
  };
  /** 上次停在哪个段的哪一句 */
  position: {
    completedAt?: string | null;
    segmentIndex: number;
    segmentId: string;
    elapsedMs: number;
    done: boolean;
    updatedAt: string | null;
    totalSegments: number;
    segmentLabel: string;
  };
};

export type ResourceItem = {
  id: string;
  lessonId?: string;
  url?: string;
  title: string;
  kind: '阅读材料' | '讲义' | '练习' | '教学视频' | '笔记' | '检索入口' | '文件';
  category: string;
  meta: string;
  source: string;
  license: string;
};

export type ResourceDetail = {
  id: string;
  lessonId?: string;
  publicCourse?: string;
  publicChapter?: string;
  url?: string;
  title: string;
  kind: string;
  source: string;
  license: string;
  chunks: { id: string; ord: number; text: string }[];
};

export type SearchHit = {
  resourceId: string;
  chunkId: string;
  title: string;
  snippet: string;
  score: number;
  ord: number;
};

export type Invite = {
  id: string;
  lessonId?: string;
  semester?: boolean;
  at: string;
  title: string;
  message: string;
  state: 'pending' | 'accepted' | 'deferred' | 'skipped';
};

const BASE = '/api/edu';

export type Voice = 'male' | 'female';
export type Plan = {
  nextTask?: string | null;
  unplaced?: number;
  lessonId?: string;
  semester?: boolean;
  deadline?: string | null;
  goal: string;
  minutes: number;
  days: (string | null)[];
  paused: boolean;
  revision: number;
  updatedAt: string;
  nextAt: string | null;
};
export type Student = { id: string; name: string; guest: boolean; plan: Plan | null };

export type SemesterSlot = {
  day: number;
  start: string;
  end: string;
  fromWeek?: number;
  toWeek?: number;
  parity?: 'odd' | 'even';
};
export type SemesterCourse = {
  course: string;
  material?: {
    lessonId: string;
    days: number;
    goal: string;
    sections: {title:string; focus:boolean}[];
    warnings: string[];
  };
  chapters: string[];
  objectives?: Record<string, string>;
  level: 'weak' | 'normal' | 'strong';
};
export type SemesterPlan = {
  unplaced?: number;
  goal?: string;
  deadline?: string;
  daysOff?: string[];
  start: string;
  weeks: number;
  minutes: number;
  major: string;
  level: string;
  courses: SemesterCourse[];
  free: SemesterSlot[];
  busy: SemesterSlot[];
};
export type SemesterSession = {
  id: string;
  week: number;
  at: string;
  minutes: number;
  course: string;
  title: string;
  kind: 'learn' | 'review' | 'catchup';
  reason: string;
  objective?: string;
  successCriteria?: string;
  state: 'planned' | 'started' | 'done' | 'missed' | 'skipped' | 'continued';
  assessment?: 'pending' | 'mastered' | 'support' | 'review';
};
export type Semester = {
  revision: number;
  plan: SemesterPlan | null;
  paused: boolean;
  sessions: SemesterSession[];
  warnings: string[];
  suggestion?: Partial<SemesterPlan>;
};
export type SemesterImport = {
  slots: SemesterSlot[];
  chapters: string[];
  extracted: string;
  warnings: string[];
};
export type TeachingRules = { text: string; revision: number };
export type LearningMemory = {
  id: string;
  kind: 'habit' | 'difficulty' | 'preference' | 'progress';
  text: string;
  source: 'home' | 'classroom' | 'practice';
  edited: boolean;
  revision: number;
  updatedAt: string;
};
export type MemoryProfile = { items: LearningMemory[]; pending: boolean };
export type Suggestion = Pick<Plan, 'goal' | 'minutes' | 'lessonId'> & { days?: Plan['days'] };
export type Dialogue = Partial<SpeechTrack> & {
  target?: Course;
  semester?: Partial<SemesterPlan>;
  reply: string;
  source: 'model' | 'local' | 'welcome';
  history: { role: 'user' | 'assistant'; text: string; at: string; channel: 'home' | 'classroom'; source: string }[];
  suggestion: Suggestion | null;
};

export function currentVoice(): Voice {
  return localStorage.getItem('kaki:voice') === 'female' ? 'female' : 'male';
}

let studentId = '';

function studentHeaders(path: string) {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (studentId && path !== '/me') headers['X-Kaki-Student'] = studentId;
  return headers;
}

export async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = studentHeaders(path);
  if (init?.body instanceof FormData) delete headers['Content-Type'];
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: { ...headers, ...init?.headers },
  });
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (typeof body.detail === 'string') detail = body.detail;
      else if (res.status === 422) detail = '请检查输入的内容和长度';
    } catch {
      /* 响应不是 JSON，保留状态码 */
    }
    if (res.status === 409 && path.startsWith('/memories/') && !/[\u4e00-\u9fff]/.test(detail)) {
      detail = '学习记忆已在别处更新，请重新读取。';
    }
    throw new Error(detail);
  }
  const data = await res.json();
  if (['/me', '/register', '/login', '/logout'].includes(path)) {
    studentId = data.id;
    startVisit(studentId);
  }
  return data as T;
}

function resourceQuery(q: string, lessonId?: string) {
  const params = new URLSearchParams({ q });
  if (lessonId) params.set('lessonId', lessonId);
  return params.toString();
}

export const api = {
  progress: (signal: AbortSignal) => req<{items: LearningProgress[]}>('/progress', {signal}),
  courses: () => req<Courses>('/courses'),
  selectCourse: (selection: CourseSelection) =>
    req<Course>('/courses/select', { method: 'POST', body: JSON.stringify(selection) }),
  prepareCourse: (id: string) => req<Course>(`/courses/${encodeURIComponent(id)}/prepare`, { method: 'POST' }),
  uploadCourse: (file: File, fields: CourseFields) => {
    const body = new FormData();
    body.append('file', file);
    for (const [key, value] of Object.entries(fields)) {
      if (value) body.append(key, value);
    }
    return req<Course>('/courses/upload', { method: 'POST', body });
  },
  me: () => req<Student>('/me'),
  account: (mode: 'register' | 'login' | 'logout', name?: string, password?: string) => {
    flushEvents();
    return req<Student>('/' + mode, {method: 'POST', body: JSON.stringify({name, password})});
  },
  plans: () => req<{plan: Plan | null; history: Plan[]}>('/plan'),
  semester: () => req<Semester>('/semester'),
  materialPlan: (lessonId: string) =>
    req<{plan: SemesterPlan; revision:number}>('/semester/material', { method:'POST', body:JSON.stringify({lessonId}) }),
  recommendCourses: (goal: string) =>
    req<{courses: SemesterCourse[]; source:'model'|'catalog'}>('/semester/recommend', { method:'POST', body:JSON.stringify({goal}) }),
  previewSemester: (plan: SemesterPlan) =>
    req<Semester>('/semester/preview', { method:'POST', body:JSON.stringify(plan) }),
  saveSemester: (revision: number, plan: SemesterPlan) =>
    req<Semester>('/semester', { method:'PUT', body:JSON.stringify({ revision, plan }) }),
  changeSemester: (revision: number, action: 'pause' | 'resume' | 'end') =>
    req<Semester>('/semester/state', { method:'POST', body:JSON.stringify({ revision, action }) }),
  openSession: (id: string) =>
    req<{lessonId: string}>(`/semester/session/${encodeURIComponent(id)}/open`, { method:'POST' }),
  moveSession: (id: string, revision: number, at: string) =>
    req<Semester>(`/semester/session/${encodeURIComponent(id)}/move`, { method:'POST', body:JSON.stringify({ revision, at }) }),
  takeDayOff: (revision: number, date: string) =>
    req<Semester>('/semester/day/off', { method:'POST', body:JSON.stringify({ revision, date }) }),
  importSemester: (kind: 'busy' | 'free' | 'chapters', input: File | string) => {
    const body = new FormData();
    body.append('kind', kind);
    if (typeof input === 'string') body.append('text', input);
    else body.append('file', input);
    return req<SemesterImport>('/semester/import', { method:'POST', body });
  },
  savePlan: (plan: Omit<Plan, 'updatedAt' | 'nextAt'>) =>
    req<{plan: Plan; history: Plan[]}>('/plan', {method: 'PUT', body: JSON.stringify(plan)}),
  teachingRules: () => req<TeachingRules>('/teaching-rules'),
  saveTeachingRules: (rules: TeachingRules) =>
    req<TeachingRules>('/teaching-rules', {method: 'PUT', body: JSON.stringify(rules)}),
  memories: () => req<MemoryProfile>('/memories'),
  reviewMemories: () => req<MemoryProfile>('/memories/review', {method: 'POST'}),
  saveMemory: (id: string, text: string, revision: number) =>
    req<MemoryProfile>(`/memories/${encodeURIComponent(id)}`, {method: 'PUT', body: JSON.stringify({text, revision})}),
  deleteMemory: (id: string, revision: number) =>
    req<MemoryProfile>(`/memories/${encodeURIComponent(id)}?revision=${revision}`, {method: 'DELETE'}),
  dialogue: () => req<Dialogue>('/dialogue'),
  clearDialogue: () => req<Dialogue>('/dialogue', {method: 'DELETE'}),
  talk: async (text: string, requestId: string, signal: AbortSignal, voice?: Voice) => {
    const done = startAction('talk');
    const result = await req<Dialogue>('/dialogue', {method: 'POST', signal, body: JSON.stringify({text, requestId, voice, streamAudio:!!voice})});
    if (!signal.aborted && result.reply?.trim()) done();
    return result;
  },
  prepareSpeechRecognition: (signal: AbortSignal) =>
    req<{ready: boolean}>('/transcribe/prepare', {method: 'POST', signal}),
  transcribe: (audio: Blob, signal: AbortSignal) =>
    req<{text: string}>('/transcribe', {method: 'POST', signal, body: audio, headers: {'Content-Type': audio.type}}),
  speech: (text: string, voice: Voice, signal: AbortSignal) =>
    req<SpeechTrack>('/speech?stream=true', {method:'POST', signal, body:JSON.stringify({text, voice})}),
  speechMarks: (url: string, signal: AbortSignal) => {
    if (!url.startsWith(BASE+'/')) throw new Error('语音时间标记地址无效');
    return req<Pick<SpeechTrack,'speechMarks'|'audioMs'>>(url.slice(BASE.length), {signal});
  },
  overview: () => req<Overview>('/overview'),
  lesson: (id: string) => req<Lesson>(`/lesson/${id}?voice=${currentVoice()}`),
  reviewLesson: (id: string, practiceId: string) =>
    req<{round: number}>(`/lesson/${id}/review`, {method:'POST', body:JSON.stringify({practiceId})}),
  hint: (practiceId: string, lessonId: string) =>
    req<{hint: string}>('/practice/hint', {method:'POST', body:JSON.stringify({practiceId, lessonId})}),
  savePosition: (id: string, body: {
    round?: number;
    segmentIndex: number; segmentId: string; scriptKey?: string; elapsedMs: number; done?: boolean; updatedMs?: number;
  }) =>
    req<{ ok: true; position: Position }>(`/lesson/${id}/position`, { method: 'POST', keepalive: true, body: JSON.stringify(body) }),
  ask: async (body: { lessonId: string; segmentId: string; scriptKey?: string; question: string; requestId?: string }, signal?: AbortSignal) => {
    const done = startAction('ask');
    const result = await req<AskTurn>('/ask', { method: 'POST', signal, body: JSON.stringify({...body, voice: currentVoice(), streamAudio:true}) });
    if (!signal?.aborted && result.answer?.trim()) done();
    return result;
  },
  submit: (body: { lessonId: string; practiceId: string; usedHint: boolean } & ({ optionId: string } | { answer: string })) =>
    req<PracticeResult>('/practice/submit', { method: 'POST', body: JSON.stringify(body) }),
  learn: () => req<LearnPage>('/learn'),
  resources: (q: string, lessonId?: string) => req<{ items: ResourceItem[]; total: number }>(`/resources?${resourceQuery(q,lessonId)}`),
  resource: (id: string) => req<ResourceDetail>(`/resources/${id}`),
  search: (q: string, lessonId?: string) => req<{ hits: SearchHit[] }>(`/search?${resourceQuery(q,lessonId)}`),
  appointment: () => req<{ at: string; label: string; state: string }>('/appointment'),
  setAppointment: (at: string) =>
    req<{ ok: true; at: string }>('/appointment', { method: 'POST', body: JSON.stringify({ at }) }),
  invites: () => req<{ items: Invite[] }>('/invites'),
  respond: (id: string, action: 'accepted' | 'deferred' | 'skipped') =>
    req<{ ok: true; invite: Invite }>(`/invites/${id}/respond`, { method: 'POST', body: JSON.stringify({ action }) }),
  health: () => req<{ ok: boolean; model: boolean; tts: boolean }>('/health'),
};
