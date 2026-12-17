import React from 'react';

type ButtonVariant = 'primary' | 'ghost' | 'danger';

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
}

const VARIANTS: Record<ButtonVariant, string> = {
  primary: 'bg-tv-focus hover:bg-blue-400 text-white shadow-[0_0_15px_rgba(59,130,246,0.4)]',
  ghost: 'bg-white/5 hover:bg-white/10 text-white border border-white/10',
  danger: 'bg-red-500/10 hover:bg-red-500/20 text-red-500 border border-red-500/20',
};

export const Button: React.FC<ButtonProps> = ({
  variant = 'ghost',
  className = '',
  type = 'button',
  ...rest
}) => (
  <button
    type={type}
    className={`rounded-xl px-6 py-2 text-sm font-bold uppercase tracking-wider transition-all ${VARIANTS[variant]} ${className}`}
    {...rest}
  />
);
