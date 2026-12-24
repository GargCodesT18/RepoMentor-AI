import '@fontsource-variable/manrope';
import '@fontsource/ibm-plex-mono/400.css';
import './styles/base.css';
import './styles/landing.css';
import './styles/workspace.css';
import './styles/explorer.css';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { lazy, StrictMode, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Link, Route, Routes } from 'react-router-dom';
import { Loading } from './components/ui';
import { Landing } from './landing/Landing';
import { Files } from './workspace/Files';
import { Assistant } from './workspace/Assistant';
import { ImpactStudio } from './workspace/ImpactStudio';
import { Investigation } from './workspace/Investigation';
import { Overview } from './workspace/Overview';
import { Reports } from './workspace/Reports';
import { Workspace } from './workspace/Workspace';

const Architecture = lazy(() => import('./workspace/Architecture'));
const query = new QueryClient({defaultOptions:{queries:{staleTime:15_000,retry:1,refetchOnWindowFocus:false}}});

createRoot(document.getElementById('root')!).render(
  <StrictMode><QueryClientProvider client={query}><BrowserRouter>
    <a className="skip" href="#main">Skip to content</a>
    <Routes>
      <Route path="/" element={<Landing/>}/>
      <Route path="/work/:id" element={<Workspace/>}>
        <Route index element={<Overview/>}/>
        <Route path="files" element={<Files/>}/>
        <Route path="architecture" element={<Suspense fallback={<Loading label="Loading graph explorer"/>}><Architecture/></Suspense>}/>
        <Route path="impact" element={<ImpactStudio/>}/>
        <Route path="investigate" element={<Investigation/>}/>
        <Route path="assistant" element={<Assistant/>}/>
        <Route path="reports" element={<Reports/>}/>
      </Route>
      <Route path="*" element={<main id="main" tabIndex={-1} className="job-page"><h1>Page not found</h1><Link to="/">Back to repositories</Link></main>}/>
    </Routes>
  </BrowserRouter></QueryClientProvider></StrictMode>,
);
