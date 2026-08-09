import { PlayProvider } from '../context/PlayProvider';
import { PlayPreferencesProvider } from '../context/PlayPreferencesProvider';
import { useSession } from '../context/SessionProvider';
import { useNotifications } from '../context/NotificationContext';

export default function AppPlayShell({ children }) {
    const { notify } = useNotifications();
    const { roster } = useSession();

    return (
        <PlayProvider onNotify={notify} roster={roster}>
            <PlayPreferencesProvider>
                {children}
            </PlayPreferencesProvider>
        </PlayProvider>
    );
}
