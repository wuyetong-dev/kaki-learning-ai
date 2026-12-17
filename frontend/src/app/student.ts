import { createContext, useContext } from 'react';
import type { Course, Courses, Dialogue, LearnPage, Overview, Student, Voice } from './api';

export type StudentState = {
  me: Student;
  courses: Courses | null;
  course?: Course;
  activateCourse: (course: Course) => void;
  preparing: boolean;
  prepareError: string;
  prepare: (id: string) => void;
  voice: Voice;
  overview: Overview | null;
  learn: LearnPage | null;
  dialogue: Dialogue | null;
  setDialogue: (value: Dialogue) => void;
  setVoice: (voice: Voice) => void;
  setMe: (me: Student) => void;
  refresh: () => void;
  openAccount: () => void;
};

export const StudentContext = createContext<StudentState | null>(null);

export function useStudent() {
  const context = useContext(StudentContext);
  if (!context) throw new Error('没有找到当前同学的会话');
  return context;
}

export const firstLessonId = 'bocaing-zhou';

export function classroomLink(id: string) {
  return '/classroom/' + encodeURIComponent(id);
}

export function courseLabel(course: Course, items: Course[]) {
  const { title, goal } = course;
  const label = course.course && course.course !== title ? title + ' · ' + course.course : title;
  if (goal && items.some(other => other.id !== course.id && other.title === title)) {
    const characters = Array.from(goal);
    return label + ' · ' + characters.slice(0, 20).join('') + (characters.length > 20 ? '…' : '');
  }
  return label;
}

export function lessonAction(learn: LearnPage | null, lessonId = learn?.lessonId) {
  if (!lessonId) return {label:'选择课程', path:'/courses'};
  const path = classroomLink(lessonId);
  if (lessonId !== learn?.lessonId) return {label:'进入课堂', path};
  const position = learn?.position;
  if (learn?.submission?.practiceId && learn.followUp?.submitted) {
    return {label:lessonId === firstLessonId ? '复习这首诗' : '复习本课', path:path + '?review=' + encodeURIComponent(learn.submission.practiceId)};
  }
  if (!position?.updatedAt) return {label:'进入课堂', path};
  if (!position.done) return {label:'继续上课', path};
  if (!learn.submission) return {label:'随堂练习', path};
  if (learn.followUp && !learn.followUp.submitted) return {label:'继续练习', path:path + '?practice=next'};
  return {label:'回顾课堂', path};
}

export function sourceLink(url?: string) {
  if (!url) return;
  try {
    const link = new URL(url);
    if (link.protocol === 'https:') return link.href;
  } catch {
    // 无法核对地址时仍允许阅读站内正文。
  }
}

export const portraits = {
  male: '/assets/academy/teacher-v1.png',
  female: '/assets/academy/teacher-f-v2.png',
};

export function dateLabel(at?: string | null) {
  if (!at) return '';
  const date = new Date(at);
  return date.toLocaleString('zh-CN', {
    month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false,
  });
}

export function errorText(err: unknown) {
  if (err instanceof Error && /[\u4e00-\u9fff]/.test(err.message)) return err.message;
  return '连接暂时中断，请稍后重试。';
}
