import React from 'react';
import { Button } from './ui/Button';
import { GlassCard } from './ui/GlassCard';
import { UserSettings } from '../../core/domain/models';

interface SettingsPanelProps {
  email: string;
  settings: UserSettings;
  onToggleAdultContent: () => void;
  onLogout: () => void;
}

export const SettingsPanel: React.FC<SettingsPanelProps> = ({
  email,
  settings,
  onToggleAdultContent,
  onLogout,
}) => (
  <div className="space-y-6">
    <GlassCard className="flex items-center justify-between">
      <div className="space-y-1">
        <h2 className="text-xl font-bold text-white tracking-wide">Estado operativo</h2>
        <p className="text-sm text-gray-400 font-light">Sesión iniciada como: {email}</p>
      </div>
      <Button variant="danger" onClick={onLogout}>
        Desconectar
      </Button>
    </GlassCard>

    <GlassCard>
      <div className="flex items-center justify-between">
        <div className="space-y-1">
          <h3 className="text-lg font-bold text-white">Preferencias de contenido</h3>
          <p className="text-sm text-gray-400 font-light">
            Gestiona qué contenido es visible en tu navegación.
          </p>
        </div>
      </div>
      <div className="mt-5 flex items-center justify-between py-3 px-4 bg-white/5 rounded-xl border border-white/5">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-red-500/10 flex items-center justify-center">
            <span className="text-lg">🔞</span>
          </div>
          <div>
            <p className="text-sm font-semibold text-white">Mostrar contenido adulto</p>
            <p className="text-xs text-gray-500">Habilita la categoría Adult Anime en la navegación.</p>
          </div>
        </div>
        <button
          onClick={onToggleAdultContent}
          aria-pressed={settings.adultContentEnabled}
          aria-label="Mostrar contenido adulto"
          className={`relative w-12 h-7 rounded-full transition-colors duration-300 ${
            settings.adultContentEnabled ? 'bg-tv-focus' : 'bg-white/10'
          }`}
        >
          <div
            className={`absolute top-0.5 left-0.5 w-6 h-6 bg-white rounded-full shadow-md transition-transform duration-300 ${
              settings.adultContentEnabled ? 'translate-x-5' : 'translate-x-0'
            }`}
          ></div>
        </button>
      </div>
    </GlassCard>
  </div>
);
