import React from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
// 两个入口独立加载。查看统计时不创建学生会话，也不产生访客事件。
const admin = /^\/admin\/?$/.test(window.location.pathname);
if (admin) document.title = '柿子智学 · 产品管理端';
const App = React.lazy(() => admin ? import('./product/Product') : import('./app/App'));

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <React.Suspense fallback={null}>
      {admin ? <App /> : <BrowserRouter><App /></BrowserRouter>}
    </React.Suspense>
  </React.StrictMode>,
);
