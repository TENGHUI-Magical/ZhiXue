<template>
  <section class="practice-reflection" aria-label="错题复盘">
    <div v-if="saved" role="status">
      <p>已存入错题本 · {{ label(choice) }}</p>
      <el-button type="primary" plain @click="openSaved">根据已确认的错因生成讲解</el-button>
    </div>
    <template v-else>
      <label>
        <strong>回看解题过程</strong>
        <textarea
          v-model="steps" rows="2" maxlength="500" :disabled="busy"
          :placeholder="stepExample"
          @input="choice = ''"
        />
      </label>
      <p aria-live="polite">
        <strong v-if="hint.type">可能是{{ label(hint.type) }}。</strong>{{ hint.reason }}
      </p>
      <label>我认为的错因
        <select v-model="choice" :disabled="busy">
          <option value="">选择错因，也可以先跳过</option>
          <option v-for="item in options" :key="item.value" :value="item.value">{{ item.label }}</option>
        </select>
      </label>
      <p>教师可在评阅时查看过程。讲解只采用题目、作答和已选错因。</p>
      <el-button type="primary" :loading="busy" :disabled="!choice || busy" @click="save">
        确认并存入错题本
      </el-button>
      <p v-if="failure" role="alert">{{ failure }}</p>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import { confirmErrorRecord, createErrorRecord, DEFAULT_COURSE_ID, newClientToken } from "../api/diagnosis";
import { getErrorRecord } from "../api/errorBook";
import { describeError, isConflict } from "../api/errors";
import { notifyStudyDataChanged } from "../composables/useStudyData";
import { ERROR_TYPE_OPTIONS, reflect, reflectionExample, sameReflection } from "../utils/practiceReflection";

const props = defineProps<{
  qId: string; kpId: string; question: string; answer: string; standard: string; type: string;
}>();
const options = ERROR_TYPE_OPTIONS;
const router = useRouter();
const label = (value: string) => options.find(item => item.value === value)?.label;
const stepExample = computed(() => "选填。" + reflectionExample(props.question));
const steps = ref("");
const choice = ref("");
const busy = ref(false);
const saved = ref(false);
const failure = ref("");
const hint = computed(() => reflect({ ...props, steps: steps.value }));
const clientToken = newClientToken();
let logId = "";
const openSaved = () => router.push({ path: "/diagnosis", query: { record: logId } });

async function save() {
  if (busy.value || saved.value || !label(choice.value)) return;
  busy.value = true;
  failure.value = "";
  const { kpId, qId, question } = props;
  const payload = {
    kpId, errorType: choice.value, studentNote: steps.value.trim(),
    correctedText: question.length <= 2000 ? question : ""
  };
  try {
    if (!logId) {
      const draft = await createErrorRecord({ ...payload, courseId: DEFAULT_COURSE_ID, clientToken, qId });
      logId = draft.logId;
    }
    try {
      const result = await confirmErrorRecord(logId, payload);
      if (result.status !== "CONFIRMED") throw new Error("错题尚未确认，请重试");
    } catch (error) {
      // 上一次确认可能已成功但响应丢失。回读一致才可视为成功。
      if (!isConflict(error) || !sameReflection(await getErrorRecord(logId), { ...payload, qId })) throw error;
    }
    saved.value = true;
    notifyStudyDataChanged({ type: "error-record", kpId });
  } catch (error) {
    failure.value = describeError(error, "未能确认，请重试");
  } finally {
    busy.value = false;
  }
}
</script>

<style scoped>
.practice-reflection {
  width: 100%;
  box-sizing: border-box;
  display: grid;
  gap: 10px;
  padding: 16px;
  margin: 10px 0;
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-sm);
  background: var(--app-surface-muted);
  color: var(--app-text);
  font-size: var(--app-fs-sm);
  line-height: 1.6;
  text-align: left;
}
label { display: grid; gap: 6px; }
textarea, select {
  box-sizing: border-box;
  width: 100%;
  padding: 9px;
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-sm);
  background: var(--app-surface);
  color: inherit;
  font: inherit;
  resize: vertical;
}
p { margin: 0; overflow-wrap: anywhere; color: var(--app-text-secondary); }
</style>
