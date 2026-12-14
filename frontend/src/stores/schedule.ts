import { defineStore } from 'pinia';
import { ref, computed } from 'vue';
import { ApiClient } from '../api/client';
import { toApiDate } from '../utils/date';
import type { Lesson, OverrideUpdateRequest, ScheduleResponse } from '../types/schedule';

export const useScheduleStore = defineStore('schedule', () => {
  const currentDate = ref<Date>(new Date());
  const lessons = ref<Lesson[]>([]);
  const loading = ref(false);
  const selectedLesson = ref<Lesson | null>(null);
  const selectedGroupId = ref<number | null>(null);

  // In-memory caching
  const cache = new Map<string, { data: Lesson[]; expires: number }>();
  const CACHE_TTL = 60000; // 1 min

  const dateKey = computed(() => toApiDate(currentDate.value));

  function changeDay(delta: number) {
    const next = new Date(currentDate.value);
    next.setDate(next.getDate() + delta);
    currentDate.value = next;
    loadSchedule();
  }

  function changeMonth(delta: number) {
    const next = new Date(currentDate.value);
    next.setMonth(next.getMonth() + delta);
    currentDate.value = next;
    loadSchedule();
  }

  function invalidateCache(dateStr?: string) {
    if (dateStr) {
      // Remove all cache entries starting with the date
      for (const k of cache.keys()) {
        if (k.startsWith(dateStr)) {
          cache.delete(k);
        }
      }
    } else {
      cache.clear();
    }
  }

  async function loadSchedule(force = false) {
    const key = dateKey.value;
    const cacheKey = `${key}_${selectedGroupId.value}`;
    const now = Date.now();

    if (!force && cache.has(cacheKey)) {
      const entry = cache.get(cacheKey)!;
      if (entry.expires > now) {
        lessons.value = entry.data;
        return;
      }
    }

    loading.value = true;
    try {
      const url = selectedGroupId.value 
        ? `/api/schedule?date=${key}&group_id=${selectedGroupId.value}` 
        : `/api/schedule?date=${key}`;
      const res = await ApiClient.get<ScheduleResponse>(url);
      lessons.value = res.lessons || [];
      cache.set(cacheKey, { data: lessons.value, expires: now + CACHE_TTL });
    } catch (e) {
      console.error('Failed to load schedule', e);
    } finally {
      loading.value = false;
    }
  }

  /**
   * Тихое обновление расписания — без включения loading-индикатора.
   * Используется для WS-обновлений, чтобы данные обновились без мерцания UI.
   */
  async function refreshSilently() {
    const key = dateKey.value;
    const cacheKey = `${key}_${selectedGroupId.value}`;
    const now = Date.now();
    try {
      const url = selectedGroupId.value 
        ? `/api/schedule?date=${key}&group_id=${selectedGroupId.value}` 
        : `/api/schedule?date=${key}`;
      const res = await ApiClient.get<ScheduleResponse>(url);
      lessons.value = res.lessons || [];
      cache.set(cacheKey, { data: lessons.value, expires: now + CACHE_TTL });
    } catch (e) {
      console.error('Failed to refresh schedule silently', e);
    }
  }

  async function updateOverride(
    time: string,
    newName?: string | null,
    newTeacher?: string | null,
    isCanceled = 0,
    options?: { newClassroom?: string | null; newTime?: string | null }
  ) {
    const payload: OverrideUpdateRequest = {
      date: dateKey.value,
      time,
      group_id: selectedGroupId.value,
      new_name: newName,
      new_teacher: newTeacher,
      is_canceled: isCanceled,
    };
    if (options && 'newClassroom' in options) {
      payload.new_classroom = options.newClassroom;
    }
    if (options?.newTime && options.newTime !== time) {
      payload.new_time = options.newTime;
    }
    await ApiClient.post('/api/override', payload);
    invalidateCache(dateKey.value);
    await loadSchedule(true);
  }

  async function deleteOverride(time: string) {
    const params = new URLSearchParams({
      date: dateKey.value,
      time,
    });
    if (selectedGroupId.value) {
      params.set('group_id', String(selectedGroupId.value));
    }
    await ApiClient.delete(`/api/override?${params.toString()}`);
    invalidateCache(dateKey.value);
    await loadSchedule(true);
  }

  return {
    currentDate,
    lessons,
    loading,
    selectedLesson,
    selectedGroupId,
    dateKey,
    changeDay,
    changeMonth,
    invalidateCache,
    loadSchedule,
    refreshSilently,
    updateOverride,
    deleteOverride,
  };
});
