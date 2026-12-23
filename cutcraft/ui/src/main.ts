import { createApp } from 'vue';
import { createPinia } from 'pinia';
import App from './App.vue';
import router from './router';
import './design/tokens.css';
import './index.css';

// Register global event bus for cross-component communication
import { bus } from './bus';
(window as any).__bus = bus;
(window as any).router = router;

const app = createApp(App);
app.use(createPinia());
app.use(router);
app.mount('#app', true);
