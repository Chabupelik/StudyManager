<script setup lang="ts">
import { ref, onMounted, watch } from 'vue';
import { ApiClient as api } from '../../api/client';
import { useUiStore } from '../../stores/ui';
import { Clock, Plus, Trash2, Edit2, Calendar as CalendarIcon, Save, X, ChevronDown, ChevronUp } from 'lucide-vue-next';

interface BaseLessonItem {
  id: number;
  lesson_number: number;
  name: string;
  teacher?: string;
  classroom?: string;
  start_time: string;
  end_time: string;
  valid_from?: string;
  valid_until?: string;
  semester?: number | null;
  is_homeroom?: number | boolean;
  is_hidden?: number | boolean;
}

interface BaseScheduleDay {
  day_of_week: number;
  lessons: BaseLessonItem[];
}

interface SemesterGroup {
  key: string;
  label: string;
  semester: number | null;
  lessons: BaseLessonItem[];
}

const uiStore = useUiStore();

const props = defineProps<{
  groupId: number;
}>();

const schedules = ref<BaseScheduleDay[]>([]);
const loading = ref(false);

const daysOfWeek = ['Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота', 'Воскресенье'];

const semesterOptions = Array.from({ length: 12 }, (_, idx) => {
  const num = idx + 1;
  return {
    value: num,
    label: formatSemesterLabel(num),
  };
});

function formatSemesterLabel(sem: number): string {
  const course = Math.ceil(sem / 2);
  return `${sem} семестр · ${course} курс`;
}

function getLegacySemesterName(valid_from?: string): string {
  if (!valid_from) return 'Постоянные пары';
  const [y, m] = valid_from.split('-');
  const year = parseInt(y, 10);
  const month = parseInt(m, 10);

  if (month >= 9 && month <= 12) {
    return `1 семестр ${year}-${year + 1}`;
  }
  return `2 семестр ${year - 1}-${year}`;
}

function getHighestSemester(): number | null {
  let maxSem: number | null = null;
  for (const day of schedules.value) {
    for (const lesson of day.lessons) {
      if (lesson.semester != null && (maxSem === null || lesson.semester > maxSem)) {
        maxSem = lesson.semester;
      }
    }
  }
  return maxSem;
}

function getSemesterGroups(day: number): SemesterGroup[] {
  const dayLessons = schedules.value.find(s => s.day_of_week === day)?.lessons || [];
  if (dayLessons.length === 0) return [];

  const numberedMap = new Map<number, BaseLessonItem[]>();
  const legacyMap = new Map<string, { label: string; lessons: BaseLessonItem[] }>();

  for (const lesson of dayLessons) {
    if (lesson.semester != null) {
      const list = numberedMap.get(lesson.semester) || [];
      list.push(lesson);
      numberedMap.set(lesson.semester, list);
    } else if (!lesson.valid_from) {
      const existing = legacyMap.get('legacy-permanent');
      if (existing) {
        existing.lessons.push(lesson);
      } else {
        legacyMap.set('legacy-permanent', {
          label: 'Постоянные пары',
          lessons: [lesson],
        });
      }
    } else {
      const legacyName = getLegacySemesterName(lesson.valid_from);
      const key = `legacy-${legacyName}`;
      const existing = legacyMap.get(key);
      if (existing) {
        existing.lessons.push(lesson);
      } else {
        legacyMap.set(key, {
          label: `Без номера · ${legacyName}`,
          lessons: [lesson],
        });
      }
    }
  }

  const sortByStartTime = (a: BaseLessonItem, b: BaseLessonItem) =>
    a.start_time.localeCompare(b.start_time);

  const numberedGroups: SemesterGroup[] = Array.from(numberedMap.entries())
    .sort(([a], [b]) => b - a)
    .map(([semester, lessons]) => ({
      key: `sem-${semester}`,
      label: formatSemesterLabel(semester),
      semester,
      lessons: lessons.sort(sortByStartTime),
    }));

  const legacyGroups: SemesterGroup[] = Array.from(legacyMap.entries()).map(([key, info]) => ({
    key,
    label: info.label,
    semester: null,
    lessons: info.lessons.sort(sortByStartTime),
  }));

  return [...numberedGroups, ...legacyGroups];
}

const expandedDays = ref<Set<number>>(new Set([0, 1, 2, 3, 4, 5]));
const expandedSemesters = ref<Set<string>>(new Set());
const hasInitializedExpanded = ref(false);
const lastSelectedSemester = ref<number | null>(null);

function semesterStateKey(day: number, groupKey: string): string {
  return `${day}:${groupKey}`;
}

function toggleDay(day: number) {
  const next = new Set(expandedDays.value);
  if (next.has(day)) {
    next.delete(day);
  } else {
    next.add(day);
  }
  expandedDays.value = next;
}

function toggleSemester(day: number, groupKey: string) {
  const stateKey = semesterStateKey(day, groupKey);
  const next = new Set(expandedSemesters.value);
  if (next.has(stateKey)) {
    next.delete(stateKey);
  } else {
    next.add(stateKey);
  }
  expandedSemesters.value = next;
}

function expandDefaultSemesters() {
  const next = new Set<string>();
  for (let day = 0; day < daysOfWeek.length; day++) {
    const groups = getSemesterGroups(day);
    if (groups.length > 0) {
      next.add(semesterStateKey(day, groups[0].key));
    }
  }
  expandedSemesters.value = next;
  hasInitializedExpanded.value = true;
}

async function loadSchedules(resetExpanded = false) {
  if (!props.groupId) return;
  loading.value = true;
  try {
    const res = await api.get(`/api/admin/base?group_id=${props.groupId}`);
    schedules.value = Array.isArray(res) ? res : [];
    if (resetExpanded || !hasInitializedExpanded.value) {
      expandDefaultSemesters();
    }
  } catch (error) {
    uiStore.showToast('Ошибка загрузки расписания', 'error');
  } finally {
    loading.value = false;
  }
}

watch(() => props.groupId, () => {
  hasInitializedExpanded.value = false;
  lastSelectedSemester.value = null;
  loadSchedules(true);
});

onMounted(() => {
  loadSchedules(true);
});

// Modal state
const isModalOpen = ref(false);
const editingLesson = ref<Partial<BaseLessonItem> & { day_of_week?: number }>({});
const isSaving = ref(false);

function openAddModal(day_of_week: number, presetSemester?: number | null) {
  const defaultStart = '08:00';
  const defaultEnd = '09:30';
  const resolvedSemester =
    presetSemester !== undefined
      ? presetSemester
      : lastSelectedSemester.value ?? getHighestSemester();

  editingLesson.value = {
    day_of_week,
    name: '',
    teacher: '',
    classroom: '',
    start_time: defaultStart,
    end_time: defaultEnd,
    semester: resolvedSemester,
    is_homeroom: 0,
    is_hidden: 0,
  };
  isModalOpen.value = true;
}

function openEditModal(day_of_week: number, lesson: BaseLessonItem) {
  editingLesson.value = {
    ...lesson,
    day_of_week,
    semester: lesson.semester ?? null,
    is_homeroom: lesson.is_homeroom ? 1 : 0,
    is_hidden: lesson.is_hidden ? 1 : 0,
  };
  isModalOpen.value = true;
}

function closeModal() {
  isModalOpen.value = false;
  editingLesson.value = {};
}

async function saveLesson() {
  if (!editingLesson.value.name || !editingLesson.value.start_time || !editingLesson.value.end_time) {
    uiStore.showToast('Заполните обязательные поля (Название, Время)', 'error');
    return;
  }
  const targetDay = editingLesson.value.day_of_week;
  const savedSemester = editingLesson.value.semester ?? null;
  const savedValidFrom = editingLesson.value.valid_from || null;
  isSaving.value = true;
  try {
    const payload = {
      lesson_number: editingLesson.value.lesson_number || 1,
      name: editingLesson.value.name,
      teacher: editingLesson.value.teacher || null,
      classroom: editingLesson.value.classroom || null,
      start_time: editingLesson.value.start_time,
      end_time: editingLesson.value.end_time,
      valid_from: savedValidFrom,
      valid_until: editingLesson.value.valid_until || null,
      semester: savedSemester,
      is_homeroom: editingLesson.value.is_homeroom ? 1 : 0,
      is_hidden: editingLesson.value.is_hidden ? 1 : 0,
    };

    if (editingLesson.value.id) {
      await api.put(`/api/admin/base/lesson/${editingLesson.value.id}`, payload);
      uiStore.showToast('Пара обновлена', 'success');
    } else {
      await api.post(`/api/admin/base/${props.groupId}/${targetDay}`, payload);
      uiStore.showToast('Пара добавлена', 'success');
    }
    lastSelectedSemester.value = savedSemester;
    closeModal();
    await loadSchedules(false);
    if (targetDay !== undefined) {
      const groupKey =
        savedSemester != null
          ? `sem-${savedSemester}`
          : savedValidFrom
            ? `legacy-${getLegacySemesterName(savedValidFrom)}`
            : 'legacy-permanent';
      const next = new Set(expandedSemesters.value);
      next.add(semesterStateKey(targetDay, groupKey));
      expandedSemesters.value = next;
    }
  } catch (error) {
    uiStore.showToast('Ошибка сохранения', 'error');
  } finally {
    isSaving.value = false;
  }
}

async function deleteLesson(id: number) {
  if (!confirm('Вы уверены, что хотите удалить эту пару?')) return;
  try {
    await api.delete(`/api/admin/base/lesson/${id}`);
    uiStore.showToast('Пара удалена', 'success');
    loadSchedules(false);
  } catch (error) {
    uiStore.showToast('Ошибка удаления', 'error');
  }
}
</script>

<template>
  <div class="space-y-4">
    <div class="flex items-center justify-between">
      <h3 class="text-sm font-bold text-app-text">Конструктор расписания</h3>
    </div>

    <div v-if="loading && schedules.length === 0" class="text-center py-8 text-app-muted text-xs">
      Загрузка расписания...
    </div>

    <div v-else class="space-y-3">
      <div v-for="(_, day) in daysOfWeek" :key="day" class="premium-card rounded-2xl overflow-hidden border border-app-border">
        <!-- Day Header -->
        <button
          @click="toggleDay(day)"
          class="w-full flex items-center justify-between p-3.5 bg-app-card-subtle hover:bg-slate-200/50 dark:hover:bg-slate-800/50 transition-colors"
        >
          <span class="font-semibold text-app-text text-sm flex items-center gap-2">
            <CalendarIcon class="w-4 h-4 text-app-accent" />
            {{ daysOfWeek[day] }}
          </span>
          <div class="flex items-center gap-3">
            <span class="text-xs font-medium text-app-muted bg-slate-200/50 dark:bg-slate-800 px-2 py-0.5 rounded-full">
              {{ schedules.find(s => s.day_of_week === day)?.lessons.length || 0 }} пар
            </span>
            <ChevronUp v-if="expandedDays.has(day)" class="w-4 h-4 text-app-muted" />
            <ChevronDown v-else class="w-4 h-4 text-app-muted" />
          </div>
        </button>

        <!-- Semester Groups List -->
        <div v-show="expandedDays.has(day)" class="p-3 bg-app-card border-t border-app-border space-y-2.5">
          <div
            v-for="group in getSemesterGroups(day)"
            :key="group.key"
            class="rounded-xl border border-app-border/70 overflow-hidden bg-slate-50/30 dark:bg-slate-900/20"
          >
            <!-- Semester Group Header -->
            <div
              class="flex items-center justify-between px-3 py-2 bg-app-card-subtle/70 hover:bg-slate-200/50 dark:hover:bg-slate-800/50 cursor-pointer select-none transition-colors"
              @click="toggleSemester(day, group.key)"
            >
              <div class="flex items-center gap-2 min-w-0">
                <ChevronUp
                  v-if="expandedSemesters.has(semesterStateKey(day, group.key))"
                  class="w-3.5 h-3.5 text-app-muted shrink-0"
                />
                <ChevronDown
                  v-else
                  class="w-3.5 h-3.5 text-app-muted shrink-0"
                />
                <span class="text-[11px] font-bold text-app-text uppercase tracking-wider truncate">
                  {{ group.label }}
                </span>
              </div>
              <div class="flex items-center gap-2 shrink-0">
                <span class="text-[11px] font-medium text-app-muted bg-slate-200/60 dark:bg-slate-800 px-2 py-0.5 rounded-full">
                  {{ group.lessons.length }} пар
                </span>
                <button
                  type="button"
                  class="p-1 rounded-lg text-app-accent hover:bg-app-accent/10 transition-colors"
                  title="Добавить пару в этот семестр"
                  @click.stop="openAddModal(day, group.semester)"
                >
                  <Plus class="w-3.5 h-3.5" />
                </button>
              </div>
            </div>

            <!-- Semester Group Lessons -->
            <div
              v-show="expandedSemesters.has(semesterStateKey(day, group.key))"
              class="p-2 space-y-2 border-t border-app-border/50"
            >
              <div
                v-for="(lesson, index) in group.lessons"
                :key="lesson.id"
                class="group flex flex-col sm:flex-row gap-3 sm:items-center justify-between p-3 rounded-xl border border-app-border/50 bg-slate-50/50 dark:bg-slate-800/20 hover:border-app-accent/30 hover:bg-app-accent/5 transition-all"
              >
                <!-- Lesson Info -->
                <div class="flex items-center gap-3">
                  <div
                    class="w-8 h-8 flex items-center justify-center rounded-lg font-bold text-xs shrink-0"
                    :class="lesson.is_homeroom ? 'bg-purple-500/15 text-purple-600 dark:text-purple-400' : 'bg-slate-200 dark:bg-slate-700 text-app-text'"
                  >
                    {{ lesson.is_homeroom ? 'КЧ' : (lesson.lesson_number || index + 1) }}
                  </div>
                  <div>
                    <div class="text-sm font-bold text-app-text flex items-center gap-2 flex-wrap">
                      <span>{{ lesson.name }}</span>
                      <span
                        v-if="lesson.is_homeroom"
                        class="text-[10px] px-2 py-0.5 rounded-full bg-purple-500/15 text-purple-600 dark:text-purple-400 font-bold border border-purple-500/30"
                      >
                        Классный час
                      </span>
                      <span
                        v-if="lesson.is_hidden"
                        class="text-[10px] px-2 py-0.5 rounded-full bg-slate-500/15 text-slate-500 dark:text-slate-400 font-bold border border-slate-500/30"
                      >
                        Скрыта
                      </span>
                    </div>
                    <div class="flex items-center gap-2 text-xs text-app-muted mt-0.5 flex-wrap">
                      <span class="flex items-center gap-1">
                        <Clock class="w-3.5 h-3.5" />
                        {{ lesson.start_time }} - {{ lesson.end_time }}
                      </span>
                      <span v-if="lesson.teacher" class="opacity-50">•</span>
                      <span v-if="lesson.teacher">{{ lesson.teacher }}</span>
                      <span v-if="lesson.classroom" class="opacity-50">•</span>
                      <span v-if="lesson.classroom">Каб. {{ lesson.classroom }}</span>
                    </div>
                    <div v-if="lesson.valid_from || lesson.valid_until" class="text-[10px] text-amber-600 dark:text-amber-400 font-medium mt-1 uppercase tracking-wide">
                      Действует: {{ lesson.valid_from ? 'с ' + lesson.valid_from : 'всегда' }} {{ lesson.valid_until ? 'по ' + lesson.valid_until : '' }}
                    </div>
                  </div>
                </div>

                <!-- Actions -->
                <div class="flex items-center gap-2 self-end sm:self-auto sm:opacity-0 sm:group-hover:opacity-100 transition-opacity">
                  <button
                    @click="openEditModal(day, lesson)"
                    class="p-2 rounded-lg text-blue-500 hover:bg-blue-50 dark:hover:bg-blue-500/10 transition-colors"
                    title="Редактировать"
                  >
                    <Edit2 class="w-4 h-4" />
                  </button>
                  <button
                    @click="deleteLesson(lesson.id)"
                    class="p-2 rounded-lg text-red-500 hover:bg-red-50 dark:hover:bg-red-500/10 transition-colors"
                    title="Удалить"
                  >
                    <Trash2 class="w-4 h-4" />
                  </button>
                </div>
              </div>
            </div>
          </div>

          <div v-if="!schedules.find(s => s.day_of_week === day)?.lessons.length" class="text-center py-4 text-xs text-app-muted italic">
            Нет пар в этот день
          </div>

          <!-- Add Button -->
          <button
            @click="openAddModal(day)"
            class="w-full mt-2 py-2.5 flex items-center justify-center gap-2 rounded-xl border border-dashed border-app-border text-app-muted hover:text-app-accent hover:border-app-accent hover:bg-app-accent/5 transition-all text-sm font-medium"
          >
            <Plus class="w-4 h-4" />
            Добавить пару
          </button>
        </div>
      </div>
    </div>

    <!-- Edit/Add Modal -->
    <div v-if="isModalOpen" class="fixed inset-0 z-50 flex items-center justify-center px-4">
      <div class="absolute inset-0 bg-black/40 backdrop-blur-sm" @click="closeModal"></div>

      <div class="relative w-full max-w-md bg-app-card rounded-2xl shadow-xl overflow-hidden border border-app-border animate-in fade-in zoom-in-95 duration-200">
        <!-- Header -->
        <div class="px-5 py-4 border-b border-app-border flex items-center justify-between bg-app-card-subtle">
          <h3 class="font-bold text-app-text text-base">
            {{ editingLesson.id ? 'Редактировать пару' : 'Добавить пару' }}
          </h3>
          <button @click="closeModal" class="text-app-muted hover:text-app-text transition-colors">
            <X class="w-5 h-5" />
          </button>
        </div>

        <!-- Body -->
        <div class="p-5 space-y-4 max-h-[70vh] overflow-y-auto">
          <div class="grid grid-cols-2 gap-4">
            <div class="space-y-1.5 col-span-2">
              <label class="text-xs font-bold text-app-muted uppercase">Название предмета *</label>
              <input type="text" v-model="editingLesson.name" placeholder="Например: Математика" class="w-full bg-slate-100 dark:bg-slate-800 border border-transparent focus:border-app-accent rounded-xl px-3 py-2 text-sm text-app-text outline-none transition-colors" />
            </div>

            <div class="space-y-1.5 col-span-2">
              <label class="text-xs font-bold text-app-muted uppercase">Семестр</label>
              <select
                v-model="editingLesson.semester"
                class="w-full bg-slate-100 dark:bg-slate-800 border border-transparent focus:border-app-accent rounded-xl px-3 py-2 text-sm text-app-text outline-none transition-colors"
              >
                <option :value="null">Без семестра (постоянная)</option>
                <option v-for="opt in semesterOptions" :key="opt.value" :value="opt.value">
                  {{ opt.label }}
                </option>
              </select>
            </div>

            <div class="space-y-1.5 col-span-2">
              <label class="text-xs font-bold text-app-muted uppercase">Преподаватель</label>
              <input type="text" v-model="editingLesson.teacher" placeholder="Фамилия И.О." class="w-full bg-slate-100 dark:bg-slate-800 border border-transparent focus:border-app-accent rounded-xl px-3 py-2 text-sm text-app-text outline-none transition-colors" />
            </div>

            <div class="space-y-1.5 col-span-2">
              <label class="text-xs font-bold text-app-muted uppercase">Кабинет (опц.)</label>
              <input type="text" v-model="editingLesson.classroom" placeholder="Например: 404 или 408/409" class="w-full bg-slate-100 dark:bg-slate-800 border border-transparent focus:border-app-accent rounded-xl px-3 py-2 text-sm text-app-text outline-none transition-colors" />
            </div>

            <div class="space-y-1.5">
              <label class="text-xs font-bold text-app-muted uppercase">Начало *</label>
              <input type="time" v-model="editingLesson.start_time" class="w-full bg-slate-100 dark:bg-slate-800 border border-transparent focus:border-app-accent rounded-xl px-3 py-2 text-sm text-app-text outline-none transition-colors" />
            </div>
            <div class="space-y-1.5">
              <label class="text-xs font-bold text-app-muted uppercase">Конец *</label>
              <input type="time" v-model="editingLesson.end_time" class="w-full bg-slate-100 dark:bg-slate-800 border border-transparent focus:border-app-accent rounded-xl px-3 py-2 text-sm text-app-text outline-none transition-colors" />
            </div>

            <div class="space-y-1.5 col-span-2">
              <label class="text-xs font-bold text-app-muted uppercase">Действует с даты (опц.)</label>
              <input type="date" v-model="editingLesson.valid_from" class="w-full bg-slate-100 dark:bg-slate-800 border border-transparent focus:border-app-accent rounded-xl px-3 py-2 text-sm text-app-text outline-none transition-colors" />
            </div>
            <div class="space-y-1.5 col-span-2">
              <label class="text-xs font-bold text-app-muted uppercase">Действует по дату (опц.)</label>
              <input type="date" v-model="editingLesson.valid_until" class="w-full bg-slate-100 dark:bg-slate-800 border border-transparent focus:border-app-accent rounded-xl px-3 py-2 text-sm text-app-text outline-none transition-colors" />
            </div>

            <!-- Homeroom Toggle -->
            <label class="col-span-2 flex items-center justify-between p-3 rounded-xl bg-slate-100/60 dark:bg-slate-800/60 border border-app-border cursor-pointer select-none hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors">
              <div class="flex flex-col pr-2">
                <span class="text-xs font-bold text-app-text">Классный час</span>
                <span class="text-[10px] text-app-muted">Отображается в расписании, но без отметок посещаемости и не учитывается в часах</span>
              </div>
              <input
                v-model="editingLesson.is_homeroom"
                :true-value="1"
                :false-value="0"
                type="checkbox"
                class="w-4 h-4 rounded text-app-accent focus:ring-app-accent bg-app-card border-app-border cursor-pointer shrink-0"
              />
            </label>

            <!-- Hidden Toggle -->
            <label class="col-span-2 flex items-center justify-between p-3 rounded-xl bg-slate-100/60 dark:bg-slate-800/60 border border-app-border cursor-pointer select-none hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors">
              <div class="flex flex-col pr-2">
                <span class="text-xs font-bold text-app-text">Не отображать в расписании</span>
                <span class="text-[10px] text-app-muted">Скрывает пару на фронте, сохраняя её для расчетов, сдвигов и нумерации</span>
              </div>
              <input
                v-model="editingLesson.is_hidden"
                :true-value="1"
                :false-value="0"
                type="checkbox"
                class="w-4 h-4 rounded text-app-accent focus:ring-app-accent bg-app-card border-app-border cursor-pointer shrink-0"
              />
            </label>
          </div>
        </div>

        <!-- Footer -->
        <div class="p-5 border-t border-app-border bg-app-card-subtle flex gap-3">
          <button @click="closeModal" class="flex-1 py-2.5 rounded-xl border border-app-border text-app-text font-bold text-sm hover:bg-slate-200/50 dark:hover:bg-slate-800 transition-colors">
            Отмена
          </button>
          <button @click="saveLesson" :disabled="isSaving" class="flex-1 py-2.5 rounded-xl bg-app-accent text-white font-bold text-sm hover:opacity-90 transition-opacity flex items-center justify-center gap-2">
            <Save v-if="!isSaving" class="w-4 h-4" />
            {{ isSaving ? 'Сохранение...' : 'Сохранить' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
