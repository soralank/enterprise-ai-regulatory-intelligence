import { createBrowserRouter, Navigate } from 'react-router-dom'
import { AppShell } from '@/components/layout/app-shell'
import { ExceptionManagementPage } from '@/pages/exception-management-page'
import { InvestigationDetailsPage } from '@/pages/investigation-details-page'
import { InvestigationsPage } from '@/pages/investigations-page'
import { KnowledgeBasePage } from '@/pages/knowledge-base-page'
import { OverviewPage } from '@/pages/overview-page'

export const router = createBrowserRouter([
  {
    path: '/',
    element: <AppShell />,
    children: [
      { index: true, element: <Navigate to="/overview" replace /> },
      { path: 'overview', element: <OverviewPage /> },
      { path: 'exceptions', element: <ExceptionManagementPage /> },
      {
        path: 'investigations/:investigationId',
        element: <InvestigationDetailsPage />,
      },
      { path: 'investigations', element: <InvestigationsPage /> },
      { path: 'knowledge-base', element: <KnowledgeBasePage /> },
      { path: '*', element: <Navigate to="/overview" replace /> },
    ],
  },
])
