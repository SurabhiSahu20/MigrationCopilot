import React, { createContext, useContext, useState, useEffect } from 'react';
import { User, RoleType } from '../api/types';
import { authApi } from '../api/client';

interface AuthContextType {
  user: User | null;
  loading: boolean;
  login: (role: RoleType, password?: string) => Promise<void>;
  logout: () => Promise<void>;
  switchRole: (role: RoleType) => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

const DEMO_PASSWORDS: Record<RoleType, string> = {
  controller: 'controller123',
  specialist: 'specialist123',
  admin: 'admin123',
  viewer: 'viewer123',
};

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  const checkUser = async () => {
    try {
      const currentUser = await authApi.me();
      setUser(currentUser);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    checkUser();
  }, []);

  const login = async (role: RoleType, password?: string) => {
    const pwd = password || DEMO_PASSWORDS[role];
    const res = await authApi.login(role, pwd);
    setUser({
      user_id: res.user_id,
      username: `${role}_user`,
      display_name: res.display_name,
      role: res.role,
    });
  };

  const logout = async () => {
    try {
      await authApi.logout();
    } finally {
      setUser(null);
    }
  };

  const switchRole = async (role: RoleType) => {
    await login(role, DEMO_PASSWORDS[role]);
  };

  return (
    <AuthContext.Provider value={{ user, loading, login, logout, switchRole }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
