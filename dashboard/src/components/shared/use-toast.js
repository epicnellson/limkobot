import { Toast } from '@base-ui/react/toast';

export function useToast() {
  const manager = Toast.useToastManager();

  return {
    success: (title) => manager.add({ title }),
    error: (title) => manager.add({ title }),
  };
}
