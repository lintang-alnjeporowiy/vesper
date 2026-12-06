// Tahap 15: soal latihan kasus aktif — dari bundel web, atau API /cases/{id}/exercise (404 = tanpa soal).
import { useEffect, useState } from 'react'
import type { Exercise } from '../api/case'
import { fetchExercise } from '../api/client'
import { EXERCISES } from '../mock/exercises'

export function useExercise(caseId: string): Exercise | null {
  const [fetched, setFetched] = useState<{ id: string; ex: Exercise | null } | null>(null)
  const bundled = EXERCISES[caseId] ?? null
  useEffect(() => {
    if (bundled) return
    let alive = true
    fetchExercise(caseId)
      .then((ex) => alive && setFetched({ id: caseId, ex }))
      .catch(() => alive && setFetched({ id: caseId, ex: null }))
    return () => {
      alive = false
    }
  }, [caseId, bundled])
  return bundled ?? (fetched?.id === caseId ? fetched.ex : null)
}
