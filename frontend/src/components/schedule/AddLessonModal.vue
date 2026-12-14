<script setup lang="ts">
import { ref } from 'vue';
import { useScheduleStore } from '../../stores/schedule';
import { useUiStore } from '../../stores/ui';
import Modal from '../common/Modal.vue';

const props = defineProps<{
  show: boolean;
}>();

const emit = defineEmits<{
  (e: 'close'): void;
}>();

const scheduleStore = useScheduleStore();
const uiStore = useUiStore();
const time = ref('');
const name = ref('');
const teacher = ref('');
const classroom = ref('');
const saving = ref(false);

async function handleSave() {
  const trimmedName = name.value.trim();
  if (!time.value || !trimmedName || saving.value) return;
  saving.value = true;
  try {
    await scheduleStore.updateOverride(
      time.value,
      trimmedName,
      teacher.value.trim() || null,
      0,
      { newClassroom: classroom.value.trim() || null }
    );
    time.value = '';
    name.value = '';
    teacher.value = '';
    classroom.value = '';
    uiStore.showToast('Пара добавлена', 'success');
    emit('close');
  } catch (e) {
    console.error('Failed to add lesson', e);
    uiStore.showToast(
      e instanceof Error ? e.message : 'Не удалось добавить пару',
      'error'
    );
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <Modal :show="props.show" title="Добавить пару" @close="emit('close')">
    <form class="space-y-3" @submit.prevent="handleSave">
      <div>
        <label for="add-lesson-time" class="text-xs text-tg-hint font-medium mb-1 block">
          Время начала <span aria-hidden="true">*</span>
        </label>
        <input
          id="add-lesson-time"
          v-model="time"
          name="time"
          type="time"
          required
          enterkeyhint="next"
          class="w-full p-3 rounded-xl bg-tg-secondaryBg border-none text-tg-text text-sm focus:ring-2 focus:ring-[#007aff] outline-none"
        />
      </div>

      <div>
        <label for="add-lesson-name" class="text-xs text-tg-hint font-medium mb-1 block">
          Название предмета <span aria-hidden="true">*</span>
        </label>
        <input
          id="add-lesson-name"
          v-model="name"
          name="name"
          type="text"
          required
          maxlength="255"
          enterkeyhint="next"
          placeholder="Например, Математика"
          class="w-full p-3 rounded-xl bg-tg-secondaryBg border-none text-tg-text text-sm focus:ring-2 focus:ring-[#007aff] outline-none"
        />
      </div>

      <div>
        <label for="add-lesson-teacher" class="text-xs text-tg-hint font-medium mb-1 block">
          Преподаватель
        </label>
        <input
          id="add-lesson-teacher"
          v-model="teacher"
          name="teacher"
          type="text"
          maxlength="255"
          enterkeyhint="next"
          placeholder="Иванов И.И."
          class="w-full p-3 rounded-xl bg-tg-secondaryBg border-none text-tg-text text-sm focus:ring-2 focus:ring-[#007aff] outline-none"
        />
      </div>

      <div>
        <label for="add-lesson-classroom" class="text-xs text-tg-hint font-medium mb-1 block">
          Кабинет
        </label>
        <input
          id="add-lesson-classroom"
          v-model="classroom"
          name="classroom"
          type="text"
          maxlength="50"
          enterkeyhint="done"
          placeholder="Например, 305"
          class="w-full p-3 rounded-xl bg-tg-secondaryBg border-none text-tg-text text-sm focus:ring-2 focus:ring-[#007aff] outline-none"
        />
      </div>

      <div class="flex gap-2 pt-2">
        <button
          type="button"
          class="flex-1 py-3 rounded-xl bg-tg-secondaryBg text-tg-text font-semibold active:scale-95 transition-all"
          @click="emit('close')"
        >
          Отмена
        </button>
        <button
          type="submit"
          class="flex-1 py-3 rounded-xl bg-[#007aff] text-white font-semibold shadow-md active:scale-95 transition-all disabled:opacity-50"
          :disabled="!time || !name.trim() || saving"
        >
          {{ saving ? 'Сохранение...' : 'Готово' }}
        </button>
      </div>
    </form>
  </Modal>
</template>
