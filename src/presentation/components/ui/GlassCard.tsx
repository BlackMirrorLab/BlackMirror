import React from 'react';

interface GlassCardProps extends React.HTMLAttributes<HTMLDivElement> {
  children: React.ReactNode;
}

/** Dark glassmorphism panel used across settings and dashboard surfaces. */
export const GlassCard: React.FC<GlassCardProps> = ({ children, className = '', ...rest }) => (
  <div
    className={`bg-black/60 backdrop-blur-xl rounded-3xl border border-white/10 p-6 shadow-2xl ${className}`}
    {...rest}
  >
    {children}
  </div>
);
