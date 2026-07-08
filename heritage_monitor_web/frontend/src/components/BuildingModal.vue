<script setup>
import { ref } from 'vue'
import { buildingsApi } from '../api.js'

const emit = defineEmits(['close', 'created'])

const name = ref('')
const location = ref('')
const description = ref('')
const saving = ref(false)
const error = ref('')

async function submit() {
  if (!name.value.trim()) { error.value = '请输入建筑名称'; return }
  saving.value = true
  error.value = ''
  try {
    await buildingsApi.create({
      name: name.value.trim(),
      location: location.value.trim(),
      description: description.value.trim(),
    })
    emit('created')
  } catch (e) {
    error.value = e.message
  } finally { saving.value = false }
}
</script>

<template>
  <div class="modal-overlay" @click.self="emit('close')">
    <div class="modal-content">
      <button class="modal-close-btn" @click="emit('close')">&times;</button>
      <h2>添加古建筑</h2>
      <div class="form-group">
        <label>建筑名称 *</label>
        <input v-model="name" type="text" placeholder="例如：钟楼" @keyup.enter="submit" />
      </div>
      <div class="form-group">
        <label>位置</label>
        <input v-model="location" type="text" placeholder="例如：西城区" />
      </div>
      <div class="form-group">
        <label>描述</label>
        <input v-model="description" type="text" placeholder="例如：清代砖木结构" />
      </div>
      <p v-if="error" style="color:var(--red);font-size:13px;margin-bottom:8px">{{ error }}</p>
      <button class="btn btn-primary" :disabled="saving" @click="submit">
        {{ saving ? '创建中...' : '创建' }}
      </button>
    </div>
  </div>
</template>
