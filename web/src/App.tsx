import { BrowserRouter, Route } from 'react-router-dom'
import { AuthProvider, useAuth } from './auth/auth'
import { ConfigProvider } from './config'
import { IntroProvider } from './intro'
import { Frame } from './shell/Frame'
import { KeepAlive } from './shell/KeepAlive'
import { Account } from './screens/Account'
import { Admin } from './screens/admin/Admin'
import { Ask } from './screens/ask/Ask'
import { How } from './screens/How'
import { Knowledge } from './screens/knowledge/Knowledge'
import { Proof } from './screens/proof/Proof'

function NotFound() {
  return (
    <Frame>
      <main className="main"><div className="notice">No such page. Use the tabs above.</div></main>
    </Frame>
  )
}

function AdminOnly() {
  return useAuth().me.admin ? <Admin /> : <NotFound />
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <ConfigProvider>
          <IntroProvider>
          <KeepAlive>
            <Route path="/" element={<Ask />} />
            <Route path="/c/:chatId" element={<Ask />} />
            <Route path="/knowledge" element={<Knowledge />} />
            <Route path="/proof" element={<Proof />} />
            <Route path="/how" element={<How />} />
            <Route path="/account" element={<Account />} />
            <Route path="/admin" element={<AdminOnly />} />
            <Route path="*" element={<NotFound />} />
          </KeepAlive>
          </IntroProvider>
        </ConfigProvider>
      </AuthProvider>
    </BrowserRouter>
  )
}
