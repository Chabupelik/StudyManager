<script setup lang="ts">
import { ref, computed } from 'vue';
import { useAttendanceStore } from '../stores/attendance';
import { useScheduleStore } from '../stores/schedule';
import { useAuthStore } from '../stores/auth';
import { useUiStore } from '../stores/ui';
import StudentRow from '../components/attendance/StudentRow.vue';
import AttendanceSummary from '../components/attendance/AttendanceSummary.vue';
import ReasonModal from '../components/attendance/ReasonModal.vue';
import Modal from '../components/common/Modal.vue';
import SkeletonLoader from '../components/common/SkeletonLoader.vue';
import MarqueeText from '../components/common/MarqueeText.vue';
import { ChevronLeft, Edit2, Ban, RotateCcw, Trash2 } from 'lucide-vue-next';
import type { StudentAttendance } from '../types/attendance';

const attendanceStore = useAttendanceStore();
const scheduleStore = useScheduleStore();
const authStore = useAuthStore();
const uiStore = useUiStore();

const showRenameModal = ref(false);
const renameTime = ref('');
const renameName = ref('');
const renameTeacher = ref('');
const renameClassroom = ref('');
const savingEdit = ref(false);
const showDeleteModal = ref(false);
const deletingLesson = ref(false);

function openRename() {
  renameTime.value = attendanceStore.lessonTime;
  renameName.value = attendanceStore.lessonName;
  renameTeacher.value =
    attendanceStore.lessonTeacher === 'Не назначен' ? '' : attendanceStore.lessonTeacher;
  renameClassroom.value = attendanceStore.lessonClassroom;
  showRenameModal.value = true;
}

async function handleSaveRename() {
  const trimmedName = renameName.value.trim();
  const trimmedTeacher = renameTeacher.value.trim();
  const trimmedClassroom = renameClassroom.value.trim();
  const newTime = renameTime.value;
  const oldTime = attendanceStore.lessonTime;
  if (!newTime || !trimmedName || savingEdit.value) return;

  savingEdit.value = true;
  try {
    await scheduleStore.updateOverride(
      oldTime,
      trimmedName,
      trimmedTeacher || null,
      attendanceStore.isCanceled ? 1 : 0,
      {
        newClassroom: trimmedClassroom,
        newTime: newTime !== oldTime ? newTime : null,
      }
    );

    const updatedLesson = scheduleStore.lessons.find((l) => l.time === newTime);
    if (updatedLesson) {
      attendanceStore.lessonTime = updatedLesson.time;
      attendanceStore.lessonName = updatedLesson.name;
      attendanceStore.lessonTeacher = updatedLesson.teacher;
      attendanceStore.lessonClassroom = updatedLesson.classroom || '';
      attendanceStore.isCanceled = updatedLesson.canceled;
      attendanceStore.isCustom = Boolean(updatedLesson.is_custom);
      attendanceStore.isHomeroom = Boolean(updatedLesson.is_homeroom);
    } else {
      attendanceStore.lessonTime = newTime;
      attendanceStore.lessonName = trimmedName;
      attendanceStore.lessonTeacher = trimmedTeacher || 'Не назначен';
      attendanceStore.lessonClassroom = trimmedClassroom;
    }

    if (newTime !== oldTime) {
      await attendanceStore.refreshDetailsSilently();
    }

    showRenameModal.value = false;
    uiStore.showToast('Пара изменена', 'success');
  } catch (e) {
    uiStore.showToast(
      e instanceof Error ? e.message : 'Ошибка при сохранении',
      'error'
    );
  } finally {
    savingEdit.value = false;
  }
}

async function toggleCancelLesson() {
  const newCanceled = attendanceStore.isCanceled ? 0 : 1;
  const teacher =
    attendanceStore.lessonTeacher === 'Не назначен'
      ? null
      : attendanceStore.lessonTeacher;
  try {
    await scheduleStore.updateOverride(
      attendanceStore.lessonTime,
      attendanceStore.lessonName,
      teacher,
      newCanceled
    );
    attendanceStore.isCanceled = Boolean(newCanceled);
    uiStore.showToast(newCanceled ? 'Пара отменена' : 'Пара восстановлена', 'info');
  } catch (e) {
    uiStore.showToast(
      e instanceof Error ? e.message : 'Не удалось обновить статус пары',
      'error'
    );
  }
}

async function handleDeleteLesson() {
  if (deletingLesson.value) return;
  deletingLesson.value = true;
  try {
    await scheduleStore.deleteOverride(attendanceStore.lessonTime);
    showDeleteModal.value = false;
    attendanceStore.lessonTime = '';
    uiStore.switchTab('schedule');
    uiStore.showToast('Пара удалена', 'success');
  } catch (e) {
    uiStore.showToast(
      e instanceof Error ? e.message : 'Не удалось удалить пару',
      'error'
    );
  } finally {
    deletingLesson.value = false;
  }
}

function handleStatusToggle(s: StudentAttendance) {
  if (attendanceStore.isHomeroom) {
    uiStore.showToast('На классном часе отметки не ставятся', 'info');
    return;
  }
  if (s.is_attendance_exempt) {
    uiStore.showToast('Этот студент не учитывается в посещаемости', 'info');
    return;
  }
  // Cycle: 0 (Present) -> 1 (Absent) -> 2 (Excused) -> 0 (Present)
  if (s.status === 0) {
    attendanceStore.updateSingleAttendance(s.id, 1, s.reason);
  } else if (s.status === 1) {
    attendanceStore.updateSingleAttendance(s.id, 2, s.reason);
  } else {
    attendanceStore.updateSingleAttendance(s.id, 0, '');
  }
}

function handleOpenReason(s: StudentAttendance) {
  if (s.is_attendance_exempt) {
    uiStore.showToast('Этот студент не учитывается в посещаемости', 'info');
    return;
  }
  attendanceStore.pendingStudent = s;
  attendanceStore.showReasonModal = true;
}

const studentIndices = computed(() => {
  let activeCounter = 0;
  return attendanceStore.filteredStudents.map((s) =>
    s.is_attendance_exempt ? '—' : ++activeCounter
  );
});
</script>

<template>
  <div class="h-full flex flex-col overflow-hidden bg-app-canvas">
    <!-- Header with 100% Mathematically Centered Title & Teacher -->
    <header class="relative px-3 py-2 premium-header sticky top-0 z-10 flex-shrink-0 shadow-sm flex items-center justify-between min-h-[58px]">
      <!-- Left Back Button -->
      <button
        class="text-app-accent flex items-center font-bold text-sm py-1.5 px-2 rounded-xl hover:bg-blue-50 dark:hover:bg-blue-950 active:scale-95 transition-all z-10 flex-shrink-0"
        @click="uiStore.switchTab('schedule')"
      >
        <ChevronLeft class="w-5 h-5 -ml-1" />
        <span>Назад</span>
      </button>

      <!-- Absolute Centered Title & Teacher -->
      <div class="absolute inset-x-20 top-0 bottom-0 flex flex-col items-center justify-center text-center pointer-events-none px-2">
        <MarqueeText
          :text="attendanceStore.lessonName"
          class="font-bold text-[14.5px] text-app-text leading-snug w-full"
          :speed="35"
          :pause-ms="1200"
        />
        <div class="text-xs text-app-muted font-semibold w-full mt-0.5 truncate text-center">
          👨‍🏫 {{ attendanceStore.lessonTeacher || 'Преподаватель не назначен'
          }}<template v-if="attendanceStore.lessonClassroom"> · Каб. {{ attendanceStore.lessonClassroom }}</template>
        </div>
      </div>

      <!-- Right Spacer to maintain balance -->
      <div class="w-16 flex-shrink-0 pointer-events-none"></div>
    </header>

    <!-- Content List -->
    <div class="flex-1 overflow-y-auto p-4 space-y-4 pb-28">
      <!-- Admin Tools Box -->
      <div v-if="authStore.isAdmin" class="flex gap-2">
        <button
          class="flex-1 py-2.5 px-3 rounded-xl premium-card text-app-text font-bold text-xs flex items-center justify-center gap-1.5 active:scale-95 transition-all shadow-sm"
          @click="openRename"
        >
          <Edit2 class="w-3.5 h-3.5 opacity-70" />
          <span>Изменить пару</span>
        </button>
        <button
          v-if="attendanceStore.isCustom"
          type="button"
          class="flex-1 py-2.5 px-3 rounded-xl font-bold text-xs flex items-center justify-center gap-1.5 active:scale-95 transition-all shadow-sm bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300 border border-rose-200 dark:border-rose-800"
          @click="showDeleteModal = true"
        >
          <Trash2 class="w-3.5 h-3.5" />
          <span>Удалить пару</span>
        </button>
        <button
          v-else
          type="button"
          class="flex-1 py-2.5 px-3 rounded-xl font-bold text-xs flex items-center justify-center gap-1.5 active:scale-95 transition-all shadow-sm"
          :class="
            attendanceStore.isCanceled
              ? 'premium-card text-emerald-700 dark:text-emerald-400 border-emerald-300 dark:border-emerald-800'
              : 'bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300 border border-rose-200 dark:border-rose-800'
          "
          @click="toggleCancelLesson"
        >
          <RotateCcw v-if="attendanceStore.isCanceled" class="w-3.5 h-3.5" />
          <Ban v-else class="w-3.5 h-3.5" />
          <span>{{ attendanceStore.isCanceled ? 'Восстановить' : 'Отменить пару' }}</span>
        </button>
      </div>

      <!-- Homeroom Info Banner -->
      <div v-if="attendanceStore.isHomeroom" class="premium-card rounded-2xl p-4 bg-purple-500/10 border border-purple-500/20 text-center space-y-1">
        <span class="text-xs font-bold text-purple-600 dark:text-purple-400 uppercase tracking-wider block">
          🏫 Классный час
        </span>
        <p class="text-xs text-app-muted">
          Отметки посещаемости на классном часе не предусмотрены
        </p>
      </div>

      <!-- Attendance Summary -->
      <AttendanceSummary v-else />

      <!-- Student Rows Card Container -->
      <div class="premium-card rounded-2xl overflow-hidden shadow-sm">
        <div v-if="attendanceStore.loading" class="p-3">
          <SkeletonLoader type="row" :count="6" />
        </div>

        <template v-else>
          <StudentRow
            v-for="(s, index) in attendanceStore.filteredStudents"
            :key="s.id"
            :student="s"
            :index="studentIndices[index]"
            :disabled="attendanceStore.isHomeroom"
            @toggle-status="handleStatusToggle"
            @open-reason="handleOpenReason"
          />
          <div
            v-if="attendanceStore.filteredStudents.length === 0"
            class="p-8 text-center text-app-muted text-xs font-semibold"
          >
            В этой категории нет студентов
          </div>
        </template>
      </div>
    </div>

    <!-- Reason Modal -->
    <ReasonModal />

    <!-- Edit/Rename Lesson Modal -->
    <Modal :show="showRenameModal" title="Редактировать пару" @close="showRenameModal = false">
      <form class="space-y-3" @submit.prevent="handleSaveRename">
        <div>
          <label for="edit-lesson-time" class="text-xs text-app-muted font-bold mb-1 block">
            Время начала <span aria-hidden="true">*</span>
          </label>
          <input
            id="edit-lesson-time"
            v-model="renameTime"
            name="time"
            type="time"
            required
            enterkeyhint="next"
            class="modal-input w-full p-3 rounded-xl border border-app-border text-sm focus:ring-2 focus:ring-app-accent outline-none"
          />
        </div>

        <div>
          <label for="edit-lesson-name" class="text-xs text-app-muted font-bold mb-1 block">
            Название предмета <span aria-hidden="true">*</span>
          </label>
          <input
            id="edit-lesson-name"
            v-model="renameName"
            name="name"
            type="text"
            required
            maxlength="255"
            enterkeyhint="next"
            class="modal-input w-full p-3 rounded-xl border border-app-border text-sm focus:ring-2 focus:ring-app-accent outline-none"
          />
        </div>

        <div>
          <label for="edit-lesson-teacher" class="text-xs text-app-muted font-bold mb-1 block">
            Преподаватель
          </label>
          <input
            id="edit-lesson-teacher"
            v-model="renameTeacher"
            name="teacher"
            type="text"
            maxlength="255"
            enterkeyhint="next"
            class="modal-input w-full p-3 rounded-xl border border-app-border text-sm focus:ring-2 focus:ring-app-accent outline-none"
          />
        </div>

        <div>
          <label for="edit-lesson-classroom" class="text-xs text-app-muted font-bold mb-1 block">
            Кабинет
          </label>
          <input
            id="edit-lesson-classroom"
            v-model="renameClassroom"
            name="classroom"
            type="text"
            maxlength="50"
            enterkeyhint="done"
            placeholder="Например, 305"
            class="modal-input w-full p-3 rounded-xl border border-app-border text-sm focus:ring-2 focus:ring-app-accent outline-none"
          />
        </div>

        <div class="flex gap-2 pt-2">
          <button
            type="button"
            class="flex-1 py-3 rounded-xl bg-app-card-subtle border border-app-border text-app-text font-bold active:scale-95 transition-all"
            @click="showRenameModal = false"
          >
            Отмена
          </button>
          <button
            type="submit"
            class="flex-1 py-3 rounded-xl bg-app-accent text-white font-bold shadow-md active:scale-95 transition-all shadow-glow-blue disabled:opacity-50"
            :disabled="!renameTime || !renameName.trim() || savingEdit"
          >
            {{ savingEdit ? 'Сохранение...' : 'Сохранить' }}
          </button>
        </div>
      </form>
    </Modal>

    <!-- Delete Custom Lesson Confirm Modal -->
    <Modal :show="showDeleteModal" title="Удалить пару?" @close="showDeleteModal = false">
      <div class="space-y-4">
        <p class="text-xs text-app-muted leading-relaxed">
          Вручную добавленная пара и все отметки посещаемости на неё за выбранный день будут удалены.
        </p>
        <div class="flex gap-2">
          <button
            type="button"
            class="flex-1 py-2.5 rounded-xl bg-app-card-subtle border border-app-border text-app-text text-xs font-bold active:scale-95 transition-all"
            @click="showDeleteModal = false"
          >
            Отмена
          </button>
          <button
            type="button"
            class="flex-1 py-2.5 rounded-xl bg-red-500 text-white text-xs font-bold hover:bg-red-600 active:scale-95 transition-all disabled:opacity-50"
            :disabled="deletingLesson"
            @click="handleDeleteLesson"
          >
            {{ deletingLesson ? 'Удаление...' : 'Удалить' }}
          </button>
        </div>
      </div>
    </Modal>
  </div>
</template>

<style scoped>
/* Force input colors inside modal regardless of Telegram theme injection */
.modal-input {
  background-color: #f8fafc !important;
  color: #0f172a !important;
}

.modal-input::placeholder {
  color: #94a3b8 !important;
}
</style>
