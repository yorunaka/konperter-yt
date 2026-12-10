'use client'
import Image from 'next/image'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import React, { useEffect, useReducer } from 'react'
import { reducer, initialState } from '@/reducers/videoReducer'

const Home = () => {
  const [state, dispatch] = useReducer(reducer, initialState)
  const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:5000";
  const API_SECRET = process.env.NEXT_PUBLIC_KONPERTERYT_API_SECRET || ""
  useEffect(() => {
    dispatch({ type: 'SET_IS_CLIENT', payload: true })
  }, [])

  const handleCheckpoint = async () => {
    dispatch({ type: 'RESET_VIDEO' });
    dispatch({ type: 'SET_LOADING', payload: true })
    dispatch({ type: 'SET_ERROR', payload: null })
    try {
      const res = await fetch(`${API_URL}/checkpoint`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', "X-API-KEY": API_SECRET },
        body: JSON.stringify({ link: state.link }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.error || 'Failed to fetch checkpoint')
      dispatch({ type: 'SET_VIDEO_DETAILS', payload: data })
      dispatch({ type: 'SET_QUALITIES', payload: data.qualities })
    } catch (err) {
      console.error('Checkpoint error:', err)
      dispatch({ type: 'SET_ERROR', payload: 'Invalid YouTube link or internal error.' })
    } finally {
      dispatch({ type: 'SET_LOADING', payload: false })
    }
  }

  const handleConvert = async () => {
    if (!state.selectedQuality) {
      dispatch({ type: 'SET_ERROR', payload: 'Please select video quality first' })
      return
    }

    dispatch({ type: 'SET_LOADING', payload: true })
    dispatch({ type: 'SET_ERROR', payload: null })

    try {
      const res = await fetch(`${API_URL}/convert`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', "X-API-KEY": API_SECRET  },
        body: JSON.stringify({ link: state.link, itag: state.selectedQuality }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.error || 'Conversion failed')

      dispatch({ type: 'SET_DOWNLOAD_URL', payload: data.download_url })
    } catch (err) {
      console.error('Convert error:', err)
      dispatch({ type: 'SET_ERROR', payload: 'Conversion failed. Please try again.' })
    } finally {
      dispatch({ type: 'SET_LOADING', payload: false })
    }
  }

  const formatDuration = (seconds: number) => {
    const mins = Math.floor(seconds / 60)
    const secs = seconds % 60
    return `${mins} min ${secs.toString().padStart(2, '0')} sec`
  }

  return (
    <div className="min-h-screen px-4 py-8 bg-gray-100 flex justify-center items-center">
      <div className="relative w-full max-w-2xl bg-white rounded-xl shadow-xl p-6">

        {state.videoDetails?.thumbnail_url && (
          <div className="absolute inset-0 -z-0 opacity-30 blur-xl overflow-hidden">
            <Image
              src={state.videoDetails.thumbnail_url}
              alt="Video Thumbnail"
              fill
              className="object-cover"
            />
          </div>
        )}

        <div className="relative z-10">
          <h1 className="text-3xl font-bold text-center mb-2">Konperter Yutub</h1>
          <p className="text-center text-gray-600">Convert your YouTube videos to MP4</p>
          <p className="text-center text-gray-600 mb-6">made by<span className='text-blue-500 hover:cursor-pointer' > Yorunaka</span></p>


          <div className="flex flex-col gap-2 items-center justify-center mb-4">
            <input
              type="text"
              placeholder="Paste YouTube link"
              value={state.link}
              onChange={(e) => dispatch({ type: 'SET_LINK', payload: e.target.value })}
              className="w-full sm:w-3/4 px-4 py-2 rounded border shadow-sm"
            />
            <button
              onClick={handleCheckpoint}
              className="px-4 py-2 bg-blue-600 text-white rounded hover:bg-blue-700 transition"
            >
              Search
            </button>
            </div>
            {state.loading && <p className="text-center text-gray-600 mb-4">Loading...</p>}
            {state.error && <p className="text-center text-red-500 mb-4">{state.error}</p>}

            {state.videoDetails && state.isClient && (
              <div className="text-center mt-4 text-gray-800">
                <Image
                  src={state.videoDetails.thumbnail_url}
                  alt="Video Thumbnail"
                  width={320}
                  height={180}
                  className="rounded-lg mx-auto mb-4"
                />
                <h2 className="text-xl font-semibold mb-1">{state.videoDetails.title}</h2>
                <p><strong>Duration:</strong> {formatDuration(state.videoDetails.length)}</p>
                <p><strong>Author:</strong> {state.videoDetails.author}</p>

                <div className="mt-4">
                  <Select onValueChange={(val) => dispatch({ type: 'SET_SELECTED_QUALITY', payload: val })}>
                    <SelectTrigger className="w-full sm:w-64 mx-auto">
                      <SelectValue placeholder="Select quality" />
                    </SelectTrigger>
                    <SelectContent className="bg-white">
                      {state.qualities.map((q, idx) => (
                        <SelectItem className="hover:bg-slate-200" key={idx} value={q.itag.toString()}>
                          {q.quality} {q.filesize_mb ? `(${q.filesize_mb} MB)` : ''}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>

                <div className="mt-4">
                  <button
                    onClick={handleConvert}
                    className="px-4 py-2 bg-blue-600 text-white rounded hover:bg-blue-700 transition"
                  >
                    Convert
                  </button>
                </div>

                {state.downloadUrl && (
                  <div className="mt-4">
                    <a
                      href={state.downloadUrl}
                      download
                      className="inline-block px-4 py-2 bg-green-600 text-white rounded hover:bg-green-700 transition"
                    >
                      Download Video
                    </a>
                  </div>
                )}
              </div>
            )}

          </div>

      </div>
    </div>
  )
}

export default Home