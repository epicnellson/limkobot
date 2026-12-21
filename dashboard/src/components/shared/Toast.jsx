import { Toast } from '@base-ui/react/toast';

function ToastList() {
  const { toasts } = Toast.useToastManager();

  return toasts.map((toast) => (
    <Toast.Root
      key={toast.id}
      toast={toast}
      className="w-full rounded-md border border-border bg-card text-card-foreground shadow-lg transition-opacity duration-150 data-[starting-style]:opacity-0 data-[ending-style]:opacity-0"
    >
      <Toast.Content className="flex flex-col gap-0.5 p-3">
        <Toast.Title className="text-sm font-medium text-foreground" />
        <Toast.Description className="text-sm text-muted-foreground" />
      </Toast.Content>
    </Toast.Root>
  ));
}

export function ToastProvider({ children }) {
  return (
    <Toast.Provider>
      {children}
      <Toast.Portal>
        <Toast.Viewport className="fixed top-0 right-0 z-50 flex w-full max-w-sm flex-col gap-2 p-4 outline-none sm:top-4 sm:right-4">
          <ToastList />
        </Toast.Viewport>
      </Toast.Portal>
    </Toast.Provider>
  );
}
