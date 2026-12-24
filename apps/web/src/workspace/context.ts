import { useOutletContext } from 'react-router-dom';
import type { Metadata, SourceAddress } from '../contracts';

export interface WorkspaceContext { id: string; metadata: Metadata; openSource: (address: SourceAddress) => void }
export const useWorkspace = () => useOutletContext<WorkspaceContext>();
