<template>
  <section class="time-filter">
    <div class="filter-group">
      <button
        v-for="range in timeRanges"
        :key="range.key"
        :class="['filter-btn', { active: activeRange === range.key }]"
        @click="$emit('update:activeRange', range.key)"
      >
        {{ range.label }}
      </button>
    </div>
  </section>
</template>

<script setup lang="ts">
defineProps<{
  activeRange: string
  timeRanges: Array<{ key: string; label: string }>
}>()

defineEmits<{
  'update:activeRange': [value: string]
}>()
</script>

<style scoped>
.time-filter {
  display: flex;
  justify-content: flex-end;
}

.filter-group {
  display: inline-flex;
  gap: 2px;
  background: var(--bg-100);
  border: 1px solid var(--glass-hairline);
  border-radius: var(--radius-full);
  padding: 3px;
}

.filter-btn {
  padding: 6px 18px;
  border: none;
  background: transparent;
  border-radius: var(--radius-full);
  font-size: 0.78rem;
  font-weight: 500;
  color: var(--text-secondary);
  cursor: pointer;
  transition: all var(--transition-fast);
  font-family: var(--font-sans);
}

.filter-btn.active {
  background: var(--bg-0);
  color: var(--text-primary);
  box-shadow: var(--shadow-xs);
  font-weight: 600;
}

.filter-btn:not(.active):hover {
  color: var(--text-primary);
}
</style>