import { SearchX } from 'lucide-react'
import { Link } from 'react-router-dom'
import { buttonClasses } from '@/components/ui/button'
import { EmptyState, PageContainer } from '@/components/ui/primitives'
import { useDocumentTitle } from '@/lib/hooks'

export default function NotFoundPage() {
  useDocumentTitle('Page not found')
  return (
    <PageContainer>
      <EmptyState
        icon={SearchX}
        title="Page not found"
        description="That link doesn’t lead anywhere. It may be mistyped or out of date."
        action={
          <Link to="/" className={buttonClasses('primary', 'md')}>
            Go to Home
          </Link>
        }
      />
    </PageContainer>
  )
}
