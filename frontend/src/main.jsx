import { createRoot } from 'react-dom/client'
import '@fontsource/inter/400.css'
import '@fontsource/inter/500.css'
import '@fontsource/inter/600.css'
import '@fontsource/inter/700.css'
import '@fontsource/arimo/400.css'
import '@fontsource/arimo/400-italic.css'
import '@fontsource/arimo/700.css'
import '@fontsource/arimo/700-italic.css'
import '@fontsource/dseg7-classic'
import './styles/tokens.css'
import './styles/typography.css'
import './styles/reset.css'
import './styles/animations.css'
import './styles/layout.css'
import './styles/components.css'
import './styles/mobile.css'
import './index.css'
import './styles/light.css'
import '@fortawesome/fontawesome-free/css/fontawesome.min.css'
import '@fortawesome/fontawesome-free/css/solid.min.css'
import '@fortawesome/fontawesome-free/css/v4-shims.min.css'
import App from './App.jsx'
import { NotificationProvider } from './context/NotificationContext.jsx'
import { installApiFetchGuard } from './utils/pairToken.js'
import { installPlayNarrowClass } from './utils/playNarrow.js'
import { applyLook, loadLook } from './utils/look.js'
import { installDesktopPresence } from './utils/desktopPresence.js'

applyLook(loadLook()) // before the first paint
installApiFetchGuard()
installPlayNarrowClass()
installDesktopPresence()

createRoot(document.getElementById('root')).render(
  <NotificationProvider>
    <App />
  </NotificationProvider>,
)
