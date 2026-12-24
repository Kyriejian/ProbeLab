import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import './index.css';
import { applyAppearanceToDOM, loadStoredAppearance } from './theme';

const initial = loadStoredAppearance();
applyAppearanceToDOM(initial.mode, initial.appearance);

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
