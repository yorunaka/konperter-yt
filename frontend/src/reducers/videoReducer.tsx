/* eslint-disable @typescript-eslint/no-explicit-any */
export type State = {
    link: string
    videoDetails: any
    selectedQuality: string
    qualities: any[]
    error: string | null
    loading: boolean
    downloadUrl: string | null
    isClient: boolean
  }
  
  export type Action =
    | { type: 'SET_LINK'; payload: string }
    | { type: 'SET_VIDEO_DETAILS'; payload: any }
    | { type: 'SET_QUALITIES'; payload: any[] }
    | { type: 'SET_SELECTED_QUALITY'; payload: string }
    | { type: 'SET_ERROR'; payload: string | null }
    | { type: 'SET_LOADING'; payload: boolean }
    | { type: 'SET_DOWNLOAD_URL'; payload: string | null }
    | { type: 'SET_IS_CLIENT'; payload: boolean }
    | { type: 'RESET_VIDEO'}
  
  export const initialState: State = {
    link: '',
    videoDetails: null,
    selectedQuality: '',
    qualities: [],
    error: null,
    loading: false,
    downloadUrl: null,
    isClient: false,
  }
  
  export function reducer(state: State, action: Action): State {
    switch (action.type) {
      case 'SET_LINK':
        return { ...state, link: action.payload }
      case 'SET_VIDEO_DETAILS':
        return { ...state, videoDetails: action.payload }
      case 'SET_QUALITIES':
        return { ...state, qualities: action.payload }
      case 'SET_SELECTED_QUALITY':
        return { ...state, selectedQuality: action.payload }
      case 'SET_ERROR':
        return { ...state, error: action.payload }
      case 'SET_LOADING':
        return { ...state, loading: action.payload }
      case 'SET_DOWNLOAD_URL':
        return { ...state, downloadUrl: action.payload }
      case 'SET_IS_CLIENT':
        return { ...state, isClient: action.payload }
      case 'RESET_VIDEO':
      return {
        ...state,
        videoDetails: null,
        qualities: [],
        selectedQuality: '',
        downloadUrl: null,
        error: null,
      };
      default:
        return state
    }
  }
  