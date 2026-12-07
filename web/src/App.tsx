import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { ConfigProvider } from './config'
import { Frame } from './shell/Frame'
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

export default function App() {
  return (
    <BrowserRouter>
      <ConfigProvider>
        <Routes>
          <Route path="/" element={<Ask />} />
          <Route path="/knowledge" element={<Knowledge />} />
          <Route path="/proof" element={<Proof />} />
          <Route path="/how" element={<How />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </ConfigProvider>
    </BrowserRouter>
  )
}
