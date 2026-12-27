import { createBrowserRouter, Navigate } from 'react-router-dom'
import { ProtectedWorkspace } from '@/app/protected-workspace'
import { ExceptionManagementPage } from '@/pages/exception-management-page'
import { InvestigationDetailsPage } from '@/pages/investigation-details-page'
import { InvestigationsPage } from '@/pages/investigations-page'
import { KnowledgeBasePage } from '@/pages/knowledge-base-page'
import { OverviewPage } from '@/pages/overview-page'
import { LoginPage } from '@/pages/login-page'

export const router = createBrowserRouter([
  { path: '/login', element: <LoginPage /> },
  {
    path: '/',
    element: <ProtectedWorkspace />,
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
