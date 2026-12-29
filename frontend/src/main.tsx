import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import { DialogProvider, ErrorBoundary } from './components/ui';
import './index.css';
import { applyAppearanceToDOM, loadStoredAppearance } from './theme';

const initial = loadStoredAppearance();
applyAppearanceToDOM(initial.mode, initial.appearance);

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ErrorBoundary fallbackTitle="工作台渲染异常">
      <DialogProvider>
        <App />
      </DialogProvider>
    </ErrorBoundary>
  </React.StrictMode>,
);
