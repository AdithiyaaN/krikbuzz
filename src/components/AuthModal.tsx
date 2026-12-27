import React, { useState } from 'react';
import { X, User, Lock, Mail, ArrowRight } from 'lucide-react';
import { useAuth } from '../auth/AuthContext';

interface AuthModalProps { isOpen: boolean; onClose: () => void; onLoginSuccess: (username: string, email: string) => void; }

export const AuthModal: React.FC<AuthModalProps> = ({ isOpen, onClose, onLoginSuccess }) => {
  const [isRegister, setIsRegister] = useState(false);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [username, setUsername] = useState('');
  const [pending, setPending] = useState(false);
  const { login, register, error, clearError } = useAuth();
  if (!isOpen) return null;
  const closeModal = () => {
    setIsRegister(false);
    setPassword('');
    clearError();
    onClose();
  };
  const submit = async (event: React.FormEvent) => {
    event.preventDefault(); setPending(true); clearError();
    try { if (isRegister) await register(username, email, password); else await login(email, password); onLoginSuccess(username, email); closeModal(); }
    catch { /* Error is rendered from AuthContext. */ }
    finally { setPending(false); }
  };
  return <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
    <div className="bg-[#151E27] border border-[#25313D] rounded-3xl max-w-md w-full p-6 lg:p-8 shadow-2xl relative">
      <button onClick={closeModal} aria-label="Close" className="absolute top-6 right-6 w-9 h-9 rounded-xl bg-[#111820] border border-[#25313D] text-[#8995A3] hover:text-[#F5F7FA] flex items-center justify-center"><X className="w-5 h-5" /></button>
      <div className="mb-6"><div className="w-12 h-12 rounded-2xl bg-[#B8F34A] flex items-center justify-center font-black text-[#090D12] text-xl mb-4">KB</div><h2 className="text-2xl font-black">{isRegister ? 'Create Krikbuzz Account' : 'Welcome Back to Krikbuzz'}</h2><p className="text-xs text-[#8995A3] mt-1">{isRegister ? 'Create an account to save predictions and join fan chat' : 'Sign in to access predictions, points and fan chat'}</p></div>
      <form onSubmit={submit} className="space-y-4">
        {isRegister && <label className="block text-xs font-semibold text-[#8995A3] uppercase">Username<div className="relative mt-1.5"><User className="absolute left-4 top-3.5 w-5 h-5 text-[#8995A3]" /><input value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" required className="w-full bg-[#111820] border border-[#25313D] focus:border-[#B8F34A] rounded-2xl pl-12 pr-4 py-3.5 text-sm text-[#F5F7FA] outline-none" /></div></label>}
        <label className="block text-xs font-semibold text-[#8995A3] uppercase">Email Address<div className="relative mt-1.5"><Mail className="absolute left-4 top-3.5 w-5 h-5 text-[#8995A3]" /><input type="email" value={email} onChange={e => setEmail(e.target.value)} autoComplete="email" required className="w-full bg-[#111820] border border-[#25313D] focus:border-[#B8F34A] rounded-2xl pl-12 pr-4 py-3.5 text-sm text-[#F5F7FA] outline-none" /></div></label>
        <label className="block text-xs font-semibold text-[#8995A3] uppercase">Password<div className="relative mt-1.5"><Lock className="absolute left-4 top-3.5 w-5 h-5 text-[#8995A3]" /><input type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete={isRegister ? 'new-password' : 'current-password'} minLength={8} required className="w-full bg-[#111820] border border-[#25313D] focus:border-[#B8F34A] rounded-2xl pl-12 pr-4 py-3.5 text-sm text-[#F5F7FA] outline-none" /></div></label>
        {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
        <button disabled={pending} className="w-full bg-[#B8F34A] disabled:opacity-60 text-[#090D12] font-extrabold py-4 rounded-2xl flex items-center justify-center gap-2 mt-2"><span>{pending ? 'Please wait…' : isRegister ? 'Create Account' : 'Sign In'}</span><ArrowRight className="w-4 h-4" /></button>
      </form>
      <div className="mt-6 pt-6 border-t border-[#25313D] text-center"><button onClick={() => { setIsRegister(!isRegister); clearError(); }} className="text-xs text-[#8995A3] hover:text-[#F5F7FA]">{isRegister ? 'Already have an account? Sign in' : "Don't have an account? Create one"}</button></div>
    </div>
  </div>;
};
