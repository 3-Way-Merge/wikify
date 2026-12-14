<script setup>
// 자리표시: S03 우측 챗봇. 답변의 [n]을 누르면 open-citation을 올린다
// payload: { wiki_page_id, section_title, source_chunk_id }
defineEmits(["open-citation"]);
</script>

<template>
  <p class="empty">챗봇 준비 중</p>
</template>
