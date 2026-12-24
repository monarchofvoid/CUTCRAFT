import { createApp } from 'vue';
import { createPinia } from 'pinia';
import App from './App.vue';
import router from './router';
import '@fontsource-variable/archivo/wdth.css';
import '@fontsource-variable/archivo/index.css';
import '@fontsource-variable/spline-sans-mono/index.css';
import '@fontsource-variable/noto-sans-devanagari/index.css';
import './design/tokens.css';
import './index.css';
import faviconUrl from './assets/favicon.svg';

const icon = document.createElement('link');
icon.rel = 'icon';
icon.type = 'image/svg+xml';
icon.href = faviconUrl;
document.head.appendChild(icon);

const app = createApp(App);
app.use(createPinia());
app.use(router);
app.mount('#app', true);
