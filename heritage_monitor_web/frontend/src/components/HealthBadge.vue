<script setup>
defineProps({
  label: { type: String, default: '--' },
  large: { type: Boolean, default: false },
})
</script>

<template>
  <span :class="['health-badge', label, { large }]">{{ label }}</span>
</template>
