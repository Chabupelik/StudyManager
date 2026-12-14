export interface Lesson {
  time: string;
  name: string;
  teacher: string;
  classroom?: string | null;
  canceled: boolean;
  absent_count: number;
  is_current?: boolean;
  is_homeroom?: boolean;
  is_custom?: boolean;
  lesson_number?: number | null;
}

export interface ScheduleResponse {
  date: string;
  lessons: Lesson[];
}

export interface OverrideUpdateRequest {
  date: string;
  time: string;
  new_time?: string | null;
  group_id?: number | null;
  new_name?: string | null;
  new_teacher?: string | null;
  new_classroom?: string | null;
  is_canceled: number;
}
