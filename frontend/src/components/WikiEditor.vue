<script setup>
// FR-11 직접 편집: CodeMirror 마크다운 편집과 미리보기(v-model:preview). Mod-s로 save를 올린다
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { EditorView, basicSetup } from "codemirror";
import { markdown } from "@codemirror/lang-markdown";
import WikiReader from "@/components/WikiReader.vue";
import { renderWiki } from "@/lib/markdown";
import { usePagesStore } from "@/stores/pages";

const props = defineProps({ modelValue: { type: String, required: true } });
const emit = defineEmits(["update:modelValue", "save", "cite"]);

const pages = usePagesStore();
const host = ref(null);
const preview = defineModel("preview", { type: Boolean, default: false });
const previewDoc = computed(() =>
  preview.value ? renderWiki(props.modelValue, pages.bySlug) : null
);
let view;

onMounted(() => {
  // 새로 연 편집기는 늘 편집 화면에서 시작한다
  preview.value = false;
  view = new EditorView({
    doc: props.modelValue,
    parent: host.value,
    extensions: [
      basicSetup,
      markdown(),
      EditorView.lineWrapping,
      EditorView.contentAttributes.of({ "aria-label": "마크다운 본문 편집" }),
      // 키맵 패키지(@codemirror/view)를 따로 들이지 않으려고 keydown에서 직접 잡는다
      EditorView.domEventHandlers({
        keydown(e) {
          if (!(e.metaKey || e.ctrlKey) || (e.key !== "s" && e.code !== "KeyS")) return false;
          e.preventDefault();
          emit("save");
          return true;
        },
      }),
      EditorView.updateListener.of((u) => {
        if (u.docChanged) emit("update:modelValue", u.state.doc.toString());
      }),
    ],
  });
  view.focus();
});
onBeforeUnmount(() => view?.destroy());

// 미리보기에서 돌아오면 다시 편집기에 커서를 둔다
watch(preview, async (on) => {
  if (on) return;
  await nextTick();
  view?.focus();
});
</script>

<template>
  <div v-show="!preview" ref="host" class="wiki-editor"></div>
  <WikiReader v-if="previewDoc" :doc="previewDoc" @cite="emit('cite', $event)" />
</template>
