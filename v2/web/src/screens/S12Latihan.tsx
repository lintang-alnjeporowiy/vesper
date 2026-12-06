// Tahap 15: layar latihan soal — soal kasus contoh aktif (cases/<id>.soal.json) dengan kunci dari engine.
import { ExercisePanel } from '../components/Exercise'
import { Badge, Note, ScreenHeader } from '../components/ui'
import { useExercise } from '../lib/useExercise'
import { CASES } from '../mock/case'
import { EXERCISES } from '../mock/exercises'
import { usePlanner } from '../store'

export default function S12Latihan() {
  const meta = usePlanner((s) => s.caseData.meta)
  const setScreen = usePlanner((s) => s.setScreen)
  const ex = useExercise(meta.id)
  const withSoal = CASES.filter((c) => c.id in EXERCISES).map((c) => c.name)
  return (
    <>
      <ScreenHeader step={12} kind="latihan" title="Latihan soal" lead="Soal latihan kasus contoh: teks penugasan, data yang diberikan, dan pertanyaan Bagian A (rantai manual) dan B (optimasi & skenario). Kunci jawaban dihitung engine saat diminta." badge={ex ? <Badge kind="input">{ex.questions.length} pertanyaan</Badge> : undefined} />
      {ex ? (
        <ExercisePanel ex={ex} caseId={meta.id} />
      ) : (
        <Note>
          Kasus aktif ({meta.name}) belum punya soal latihan. Soal tersedia untuk: {withSoal.join(', ') || '–'} — buka kasusnya di{' '}
          <button type="button" onClick={() => setScreen(0)} className="cursor-pointer border-0 bg-transparent p-0 text-[13px] text-biru-teks underline decoration-dotted">Beranda</button>.
        </Note>
      )}
    </>
  )
}
