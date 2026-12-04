<script setup lang="ts">
import { computed } from 'vue';
import type { StudentAttendance } from '../../types/attendance';
import { useAuthStore } from '../../stores/auth';
import Avatar from '../common/Avatar.vue';
import { triggerHaptic } from '../../utils/telegram';
import { Check, Edit3, Ban } from 'lucide-vue-next';

const props = defineProps<{
  student: StudentAttendance;
  index: number | string;
  disabled?: boolean;
}>();

const emit = defineEmits<{
  (e: 'toggleStatus', student: StudentAttendance): void;
  (e: 'openReason', student: StudentAttendance): void;
}>();

const authStore = useAuthStore();
const isMe = computed(() => props.student.tg_id === authStore.myTgId);

function handleStatusClick() {
  if (!authStore.isAdmin || props.disabled || props.student.is_attendance_exempt) return;
  triggerHaptic('select');
  emit('toggleStatus', props.student);
}
</script>

<template>
  <div
    class="flex items-center justify-between p-3.5 bg-app-card border-b border-app-border first:rounded-t-2xl last:rounded-b-2xl last:border-b-0 transition-colors duration-150"
    :class="{
      'bg-blue-50/50 dark:bg-blue-950/30 border-l-4 !border-l-app-accent pl-2.5': isMe,
      'opacity-45 grayscale select-none': student.is_attendance_exempt,
    }"
  >
    <!-- Left: Avatar and Info -->
    <div class="flex items-center gap-3 min-w-0 flex-1 mr-2">
      <!-- Index number -->
      <span class="w-5 text-center text-[11px] font-bold text-app-muted flex-shrink-0 select-none">{{ index }}</span>
      <Avatar :tg-id="student.tg_id" :name="student.name" size="md" />

      <div class="min-w-0 flex-1">
        <div class="font-bold text-[15px] text-app-text flex items-center gap-1.5 truncate">
          <span class="truncate">{{ student.name }}</span>
          <span
            v-if="isMe"
            class="bg-app-accent text-white text-[9px] font-extrabold px-1.5 py-0.5 rounded tracking-wider uppercase shadow-sm flex-shrink-0"
          >
            Я
          </span>
          <span
            v-if="student.is_all_day && !student.is_attendance_exempt"
            class="bg-app-canvas text-app-muted text-[9.5px] font-bold px-1.5 py-0.5 rounded border border-app-border uppercase flex-shrink-0"
          >
            Весь день
          </span>
        </div>

        <div v-if="student.is_attendance_exempt" class="mt-0.5">
          <span
            class="inline-block text-[9.5px] font-bold px-1.5 py-0.5 rounded border bg-slate-500/10 text-slate-500 dark:text-slate-400 border-slate-500/20 uppercase"
          >
            Не учитывается
          </span>
        </div>

        <div
          v-else-if="student.status > 0"
          class="text-xs font-semibold truncate mt-1 flex items-center gap-1 cursor-pointer transition-opacity hover:opacity-80"
          :class="student.reason ? 'text-amber-600 dark:text-amber-400' : 'text-app-hint hover:text-app-text'"
          @click="authStore.isAdmin && !props.disabled ? emit('openReason', student) : null"
        >
          <Edit3 v-if="authStore.isAdmin && !props.disabled" class="w-3 h-3 flex-shrink-0 opacity-70" />
          <span class="truncate">{{ student.reason || '+ Добавить причину' }}</span>
        </div>
      </div>
    </div>

    <!-- Right: Status Button -->
    <div class="flex items-center">
      <button
        class="w-10 h-10 rounded-xl flex items-center justify-center font-bold text-sm transition-all duration-150 select-none shadow-sm"
        :class="{
          'bg-slate-100 text-slate-400 dark:bg-slate-800/70 dark:text-slate-500 border border-slate-200 dark:border-slate-700 cursor-not-allowed': student.is_attendance_exempt,
          'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300 border border-emerald-300 dark:border-emerald-800': !student.is_attendance_exempt && student.status === 0,
          'bg-rose-500 text-white font-black shadow-glow-rose': !student.is_attendance_exempt && student.status === 1,
          'bg-amber-500 text-white font-black shadow-glow-amber': !student.is_attendance_exempt && student.status === 2,
          'cursor-pointer active:scale-90 hover:brightness-105': authStore.isAdmin && !props.disabled && !student.is_attendance_exempt,
          'cursor-not-allowed opacity-40': props.disabled && !student.is_attendance_exempt,
          'cursor-default opacity-80': !authStore.isAdmin && !props.disabled && !student.is_attendance_exempt,
        }"
        :disabled="!authStore.isAdmin || props.disabled || !!student.is_attendance_exempt"
        @click="handleStatusClick"
      >
        <Ban v-if="student.is_attendance_exempt" class="w-4 h-4" />
        <Check v-else-if="student.status === 0" class="w-4 h-4 stroke-[3]" />
        <span v-else-if="student.status === 1">Н</span>
        <span v-else-if="student.status === 2">У</span>
      </button>
    </div>
  </div>
</template>
