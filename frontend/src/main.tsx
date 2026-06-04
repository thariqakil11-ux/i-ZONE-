import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './DocLensApp';
import './index.css';
import './doclens.css';

createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
