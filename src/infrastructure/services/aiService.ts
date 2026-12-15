import { ChatMessage } from '../../core/domain/models';

export const generateStreamResponse = async (
  _prompt: string,
  _systemInstruction: string,
  _history: ChatMessage[],
  _onChunk: (text: string) => void
): Promise<string> => {
  throw new Error('La integración de IA no está configurada en este proyecto.');
};

export const checkConnection = async (): Promise<boolean> => {
  try {
    const baseUrl = import.meta.env.VITE_API_URL || '';
    const response = await fetch(`${baseUrl}/api/health`, { signal: AbortSignal.timeout(5000) });
    return response.ok;
  } catch {
    return false;
  }
};
