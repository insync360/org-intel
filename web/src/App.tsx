import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { ConfigProvider } from './config'
import { Frame } from './shell/Frame'
import { How } from './screens/How'
import { Proof } from './screens/proof/Proof'

function Later({ part }: { part: string }) {
  return (
    <Frame>
      <main className="main"><div className="notice">This screen arrives in M9 {part}.</div></main>
    </Frame>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <ConfigProvider>
        <Routes>
          <Route path="/" element={<Later part="part B" />} />
          <Route path="/knowledge" element={<Later part="part C" />} />
          <Route path="/proof" element={<Proof />} />
          <Route path="/how" element={<How />} />
          <Route path="*" element={<Later part="(unknown page)" />} />
        </Routes>
      </ConfigProvider>
    </BrowserRouter>
  )
}
