import React, { useEffect, useRef, useState } from 'react';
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
  const dialogRef = useRef<HTMLDivElement>(null);
  const pendingRef = useRef(pending);
  const closeModalRef = useRef<() => void>(() => undefined);
  pendingRef.current = pending;
  const closeModal = () => {
    if (pendingRef.current) return;
    setIsRegister(false);
    setPassword('');
    clearError();
    onClose();
  };
  closeModalRef.current = closeModal;
  useEffect(() => {
    if (!isOpen) return;
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const dialog = dialogRef.current;
    dialog?.querySelector<HTMLElement>('input')?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        closeModalRef.current();
        return;
      }
      if (event.key !== 'Tab' || !dialog) return;
      const focusable = [...dialog.querySelectorAll<HTMLElement>('button:not([disabled]), input:not([disabled])')];
      const first = focusable[0];
      const last = focusable.at(-1);
      if (!first || !last) return;
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      previousFocus?.focus();
    };
  }, [isOpen]);
  if (!isOpen) return null;
  const submit = async (event: React.FormEvent) => {
    event.preventDefault(); setPending(true); clearError();
    try {
      if (isRegister) await register(username, email, password);
      else await login(email, password);
      onLoginSuccess(username, email);
      setIsRegister(false);
      setPassword('');
      clearError();
      onClose();
    }
    catch { /* Error is rendered from AuthContext. */ }
    finally { setPending(false); }
  };
  return <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#030504]/85 p-3 backdrop-blur-sm" onMouseDown={event => { if (event.target === event.currentTarget) closeModal(); }}>
    <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="auth-title" aria-describedby="auth-description" tabIndex={-1} className="relative w-full max-w-md border border-[#394337] bg-[#111613] p-5 shadow-2xl sm:p-7">
      <button onClick={closeModal} disabled={pending} aria-label="Close sign in" className="absolute right-4 top-4 grid h-9 w-9 place-items-center border border-[#343b35] bg-[#0b0f0d] text-[#a6b0a6] hover:text-white"><X className="h-4 w-4" /></button>
      <div className="mb-6 pr-10"><div className="mb-4 grid h-11 w-11 place-items-center border border-[#c8f36c] bg-[#c8f36c] text-base font-black tracking-[-.1em] text-[#09100a]">KB</div><p className="kb-kicker">Krikbuzz account</p><h2 id="auth-title" className="mt-2 text-2xl font-black tracking-[-.04em] text-white">{isRegister ? 'Join the match' : 'Back in the stands'}</h2><p id="auth-description" className="mt-2 text-xs leading-5 text-[#9aa59c]">{isRegister ? 'Save over predictions and join the fan conversation.' : 'Sign in to predict and take part in fan chat.'}</p></div>
      <form onSubmit={submit} className="space-y-4">
        {isRegister && <label className="block text-[10px] font-extrabold uppercase tracking-wider text-[#9ba69c]">Username<div className="relative mt-2"><User className="absolute left-3.5 top-3.5 h-4 w-4 text-[#829081]" /><input value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" required className="kb-field min-h-11 pl-10 pr-3 text-sm" /></div></label>}
        <label className="block text-[10px] font-extrabold uppercase tracking-wider text-[#9ba69c]">Email address<div className="relative mt-2"><Mail className="absolute left-3.5 top-3.5 h-4 w-4 text-[#829081]" /><input type="email" value={email} onChange={e => setEmail(e.target.value)} autoComplete="email" required className="kb-field min-h-11 pl-10 pr-3 text-sm" /></div></label>
        <label className="block text-[10px] font-extrabold uppercase tracking-wider text-[#9ba69c]">Password<div className="relative mt-2"><Lock className="absolute left-3.5 top-3.5 h-4 w-4 text-[#829081]" /><input type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete={isRegister ? 'new-password' : 'current-password'} minLength={8} required className="kb-field min-h-11 pl-10 pr-3 text-sm" /></div></label>
        {error && <p role="alert" className="kb-alert px-3 py-2.5 text-xs">{error}</p>}
        <button disabled={pending} className="kb-button-primary mt-2 min-h-12 w-full px-4 text-xs"><span>{pending ? 'Please wait…' : isRegister ? 'Create account' : 'Sign in'}</span><ArrowRight className="h-4 w-4" /></button>
      </form>
      <div className="mt-5 border-t border-[#29302a] pt-4 text-center"><button onClick={() => { setIsRegister(!isRegister); clearError(); }} className="text-xs font-semibold text-[#a1aca1] hover:text-white">{isRegister ? 'Already registered? Sign in' : "New to Krikbuzz? Create an account"}</button></div>
    </div>
  </div>;
};
