import type { ComponentType } from 'react'
import { Sidebar, TopBar, TraceDrawer } from './components/shell'
import { Wizard } from './components/Wizard'
import { useEngineSync } from './lib/engine'
import { useReviewHydrate } from './review'
import { MAP_SCREEN, usePlanner } from './store'
import S00Beranda from './screens/S00Beranda'
import S01Soal from './screens/S01Soal'
import S02Tenant from './screens/S02Tenant'
import S03Pelabuhan from './screens/S03Pelabuhan'
import S04Kapal from './screens/S04Kapal'
import S05Alat from './screens/S05Alat'
import S06Armada from './screens/S06Armada'
import S07Biaya from './screens/S07Biaya'
import S08Terminal from './screens/S08Terminal'
import S09Investasi from './screens/S09Investasi'
import S10Optimasi from './screens/S10Optimasi'
import S11Skenario from './screens/S11Skenario'
import S12Latihan from './screens/S12Latihan'
import S13PetaVariabel from './screens/S13PetaVariabel'

const SCREENS: ComponentType[] = [
  S00Beranda, S01Soal, S02Tenant, S03Pelabuhan, S04Kapal, S05Alat,
  S06Armada, S07Biaya, S08Terminal, S09Investasi, S10Optimasi, S11Skenario, S12Latihan, S13PetaVariabel,
]

export default function App() {
  const screen = usePlanner((s) => s.screen)
  useReviewHydrate()
  useEngineSync()
  const Screen = SCREENS[screen]
  const hideSidebar = usePlanner((s) => s.mapWide) && screen === MAP_SCREEN
  const wizardOpen = usePlanner((s) => s.wizardOpen)
  return (
    <div className="min-h-screen bg-white">
      <a href="#konten" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:bg-hitam focus:px-3 focus:py-2 focus:text-white">Lompat ke konten</a>
      <div className="print:hidden" inert={wizardOpen}><TopBar /></div>
      <div className="flex" inert={wizardOpen}>
        {!hideSidebar && <div className="contents print:hidden"><Sidebar /></div>}
        <main id="konten" tabIndex={-1} className="min-w-0 grow outline-none">
          <div className={`mx-auto flex flex-col gap-8 px-4 pt-6 pb-12 md:px-8 md:pt-8 print:max-w-none print:p-0 ${screen === MAP_SCREEN ? 'max-w-none' : 'max-w-[960px]'}`}>
            <Screen />
          </div>
        </main>
        <div className="contents print:hidden"><TraceDrawer /></div>
      </div>
      {wizardOpen && <Wizard />}
    </div>
  )
}
