import { createRouter, createWebHistory } from 'vue-router';
import ProjectsView from './views/ProjectsView.vue';
import EditorView from './views/EditorView.vue';

export default createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'projects', component: ProjectsView },
    { path: '/projects/:pid', name: 'editor', component: EditorView },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
});
