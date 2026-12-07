import React from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { Layout } from './components/Layout';
import { LoginPage } from './pages/LoginPage';
import { UploadPage } from './pages/UploadPage';
import { DomainsPage } from './pages/DomainsPage';
import { ProfilePage } from './pages/ProfilePage';
import { MappingPage } from './pages/MappingPage';
import { ValidationPage } from './pages/ValidationPage';
import { DedupPage } from './pages/DedupPage';
import { ReviewQueuePage } from './pages/ReviewQueuePage';
import { ReportPage } from './pages/ReportPage';

const ProtectedRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="min-h-screen bg-[#0A1120] flex items-center justify-center text-xs text-[#94A3B8]">
        Loading local session...
      </div>
    );
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  return <>{children}</>;
};

export const App: React.FC = () => {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            path="/"
            element={
              <ProtectedRoute>
                <Layout />
              </ProtectedRoute>
            }
          >
            <Route index element={<Navigate to="/upload" replace />} />
            <Route path="upload" element={<UploadPage />} />
            <Route path="domains" element={<DomainsPage />} />
            <Route path="profile" element={<ProfilePage />} />
            <Route path="mapping" element={<MappingPage />} />
            <Route path="validation" element={<ValidationPage />} />
            <Route path="dedup" element={<DedupPage />} />
            <Route path="review-queue" element={<ReviewQueuePage />} />
            <Route path="report" element={<ReportPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/login" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
};

export default App;
