import { useCallback, useState } from 'react';
import { ChatMessage } from '../domain/models';
import { generateStreamResponse } from '../../infrastructure/services/aiService';

export const useChat = () => {
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([]);
  const [promptInput, setPromptInput] = useState('');
  const [isProcessing, setIsProcessing] = useState(false);

  const sendPrompt = useCallback(
    async (systemInstruction: string) => {
      if (!promptInput.trim() || isProcessing) return;
      const prompt = promptInput;
      setPromptInput('');
      setIsProcessing(true);

      const requestHistory: ChatMessage[] = [...chatHistory, { role: 'user', text: prompt }];
      setChatHistory([...requestHistory, { role: 'model', text: '...' }]);

      try {
        let responseText = '';
        await generateStreamResponse(prompt, systemInstruction, requestHistory, (chunk) => {
          responseText += chunk;
          setChatHistory((prev) => {
            const last = prev[prev.length - 1];
            // Replace the placeholder instead of mutating the stored object.
            if (last?.role === 'model') {
              return [...prev.slice(0, -1), { role: 'model', text: responseText }];
            }
            return [...prev, { role: 'model', text: responseText }];
          });
        });
      } catch (error: any) {
        const message = `Error: ${error.message || 'IA no disponible'}`;
        setChatHistory((prev) => {
          const last = prev[prev.length - 1];
          if (last?.role === 'model' && last.text === '...') {
            return [...prev.slice(0, -1), { role: 'model', text: message }];
          }
          return [...prev, { role: 'model', text: message }];
        });
      } finally {
        setIsProcessing(false);
      }
    },
    [promptInput, isProcessing, chatHistory]
  );

  return { chatHistory, setChatHistory, promptInput, setPromptInput, isProcessing, sendPrompt };
};
