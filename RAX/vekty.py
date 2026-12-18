#!/usr/bin/env python3
"""
vekty.py - Vector Database Listing Tool

A utility to list all vectorized projects, bidders, and documents
stored in the RAG system's vector database with comprehensive statistics.
"""

import argparse
import sys
import os
from collections import defaultdict
from typing import Dict, List, Any, Optional
import logging

from rax.config import get_db_connection_string
from rax.embed.embadder import EmbeddingGenerator
import psycopg2
from psycopg2.extras import RealDictCursor

# Configure logging
logging.basicConfig(level=logging.WARNING)  # Suppress INFO logs for cleaner output
logger = logging.getLogger(__name__)


class VectorDatabaseLister:
    """
    Lists and analyzes vectorized content in the RAG system database.
    """
    
    def __init__(self):
        """Initialize the database lister."""
        # Respect quiet mode early to suppress downstream INFO logs
        if os.environ.get("RAX_QUIET"):
            try:
                logging.getLogger().setLevel(logging.ERROR)
                logging.getLogger('embadder').setLevel(logging.ERROR)
            except Exception:
                pass
        # Load database credentials using the same method as embadder.py
        try:
            self.db_connection_string = get_db_connection_string()
        except Exception as e:
            logger.warning(f"Failed to load database credentials: {e}")
            self.db_connection_string = None
        
        self.embedder = EmbeddingGenerator(self.db_connection_string)
        # Respect quiet mode to avoid noisy CLI output in dense listings
        if not os.environ.get("RAX_QUIET"):
            print("✅ Connected to vector database")
    
    def get_all_chunks(self) -> List[Dict[str, Any]]:
        """
        Retrieve all chunks from the database.
        
        Returns:
            List of all chunks with their metadata
        """
        try:
            # Direct database query to get all chunks without similarity filtering
            if not self.db_connection_string:
                logger.error("No database connection string available")
                return []
            
            import psycopg2
            from psycopg2.extras import RealDictCursor
            
            with psycopg2.connect(self.db_connection_string) as conn:
                with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                    # Query to get all chunks with their metadata
                    query = """
                    SELECT 
                        chunk_id,
                        heading,
                        content,
                        projekt_name,
                        bieter_name,
                        document_name,
                        parser_name,
                        document_type,
                        created_at
                    FROM document_embeddings 
                    ORDER BY projekt_name, bieter_name, document_name, chunk_id
                    """
                    
                    cursor.execute(query)
                    rows = cursor.fetchall()
                    
                    # Convert to list of dictionaries (RealDictCursor already returns dicts)
                    chunks = [dict(row) for row in rows]
                    
                    return chunks
            
        except Exception as e:
            logger.error(f"Failed to retrieve chunks: {e}")
            # Fallback to search method
            try:
                all_chunks = self.embedder.search_similar_chunks(
                    query_text="document",  # Generic query
                    limit=10000,  # Large limit to get all chunks
                    filters=None
                )
                return all_chunks
            except Exception as e2:
                logger.error(f"Fallback search also failed: {e2}")
                return []
    
    def analyze_chunks(self, chunks: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Analyze chunks to generate comprehensive statistics.
        
        Args:
            chunks: List of chunk dictionaries
            
        Returns:
            Dictionary containing analysis results
        """
        if not chunks:
            return {
                'total_chunks': 0,
                'projects': {},
                'bidders': {},
                'documents': {},
                'overall_stats': {}
            }
        
        # Initialize data structures
        projects = defaultdict(lambda: {
            'chunks': 0,
            'documents': set(),
            'bidders': set(),
            'total_content_length': 0
        })
        
        bidders = defaultdict(lambda: {
            'chunks': 0,
            'documents': set(),
            'projects': set(),
            'total_content_length': 0
        })
        
        documents = defaultdict(lambda: {
            'chunks': 0,
            'project': None,
            'bidder': None,
            'total_content_length': 0
        })
        
        total_content_length = 0
        
        # Process each chunk
        for chunk in chunks:
            projekt_name = chunk.get('projekt_name', 'Unknown')
            bieter_name = chunk.get('bieter_name') or 'Project Document'
            document_name = chunk.get('document_name', 'Unknown')
            content_length = len(chunk.get('content', ''))
            
            total_content_length += content_length
            
            # Update project stats
            projects[projekt_name]['chunks'] += 1
            projects[projekt_name]['documents'].add(document_name)
            projects[projekt_name]['bidders'].add(bieter_name)
            projects[projekt_name]['total_content_length'] += content_length
            
            # Update bidder stats (only if not a project document)
            if bieter_name != 'Project Document':
                bidders[bieter_name]['chunks'] += 1
                bidders[bieter_name]['documents'].add(document_name)
                bidders[bieter_name]['projects'].add(projekt_name)
                bidders[bieter_name]['total_content_length'] += content_length
            
            # Update document stats
            documents[document_name]['chunks'] += 1
            documents[document_name]['project'] = projekt_name
            documents[document_name]['bidder'] = bieter_name
            documents[document_name]['total_content_length'] += content_length
        
        # Convert sets to counts for final output
        for project_data in projects.values():
            project_data['unique_documents'] = len(project_data['documents'])
            project_data['unique_bidders'] = len(project_data['bidders'])
            del project_data['documents']
            del project_data['bidders']
        
        for bidder_data in bidders.values():
            bidder_data['unique_documents'] = len(bidder_data['documents'])
            bidder_data['unique_projects'] = len(bidder_data['projects'])
            del bidder_data['documents']
            del bidder_data['projects']
        
        overall_stats = {
            'total_chunks': len(chunks),
            'total_projects': len(projects),
            'total_bidders': len([b for b in bidders.keys() if b != 'Project Document']),
            'total_documents': len(documents),
            'total_content_length': total_content_length,
            'avg_content_per_chunk': total_content_length / len(chunks) if chunks else 0
        }
        
        return {
            'projects': dict(projects),
            'bidders': dict(bidders),
            'documents': dict(documents),
            'overall_stats': overall_stats
        }
    
    def format_size(self, size_bytes: int) -> str:
        """
        Format byte size in human-readable format.
        
        Args:
            size_bytes: Size in bytes
            
        Returns:
            Formatted size string
        """
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size_bytes < 1024.0:
                return f"{size_bytes:.1f} {unit}"
            size_bytes /= 1024.0
        return f"{size_bytes:.1f} TB"
    
    def print_analysis(self, analysis: Dict[str, Any]):
        """
        Print the analysis results in a human-readable format.
        
        Args:
            analysis: Analysis results from analyze_chunks
        """
        stats = analysis['overall_stats']
        
        print("\n" + "="*80)
        print("🗂️  VECTOR DATABASE OVERVIEW")
        print("="*80)
        
        print(f"📊 Total Chunks: {stats['total_chunks']:,}")
        print(f"🏢 Total Projects: {stats['total_projects']:,}")
        print(f"👥 Total Bidders: {stats['total_bidders']:,}")
        print(f"📄 Total Documents: {stats['total_documents']:,}")
        print(f"📝 Total Content: {self.format_size(stats['total_content_length'])}")
        print(f"📈 Avg Content/Chunk: {self.format_size(int(stats['avg_content_per_chunk']))}")
        
        # Projects section
        if analysis['projects']:
            print("\n" + "="*80)
            print("🏢 PROJECTS")
            print("="*80)
            
            for project_name, project_data in sorted(analysis['projects'].items()):
                print(f"\n📁 {project_name}")
                print(f"   Chunks: {project_data['chunks']:,}")
                print(f"   Documents: {project_data['unique_documents']:,}")
                print(f"   Bidders: {project_data['unique_bidders']:,}")
                print(f"   Content Size: {self.format_size(project_data['total_content_length'])}")
        
        # Bidders section
        if analysis['bidders']:
            print("\n" + "="*80)
            print("👥 BIDDERS")
            print("="*80)
            
            for bidder_name, bidder_data in sorted(analysis['bidders'].items()):
                if bidder_name == 'Project Document':
                    continue
                print(f"\n🏷️  {bidder_name}")
                print(f"   Chunks: {bidder_data['chunks']:,}")
                print(f"   Documents: {bidder_data['unique_documents']:,}")
                print(f"   Projects: {bidder_data['unique_projects']:,}")
                print(f"   Content Size: {self.format_size(bidder_data['total_content_length'])}")
        
        # Documents section (top 20 by chunk count)
        if analysis['documents']:
            print("\n" + "="*80)
            print("📄 TOP DOCUMENTS (by chunk count)")
            print("="*80)
            
            # Sort documents by chunk count and take top 20
            sorted_docs = sorted(
                analysis['documents'].items(),
                key=lambda x: x[1]['chunks'],
                reverse=True
            )[:20]
            
            for doc_name, doc_data in sorted_docs:
                bidder_info = f" ({doc_data['bidder']})" if doc_data['bidder'] != 'Project Document' else " (Project)"
                print(f"\n📋 {doc_name}{bidder_info}")
                print(f"   Project: {doc_data['project']}")
                print(f"   Chunks: {doc_data['chunks']:,}")
                print(f"   Content Size: {self.format_size(doc_data['total_content_length'])}")
            
            if len(analysis['documents']) > 20:
                print(f"\n... and {len(analysis['documents']) - 20} more documents")
        
        print("\n" + "="*80)
    
    def list_vectorized_content(self):
        """
        Main method to list all vectorized content with statistics.
        """
        print("🔍 Retrieving vectorized content from database...")
        
        chunks = self.get_all_chunks()
        
        if not chunks:
            print("❌ No vectorized content found in the database.")
            print("💡 Run 'python manager.py <project_name> --include-bidders' to process documents.")
            return
        
        print(f"✅ Found {len(chunks):,} chunks in the database")
        
        print("📊 Analyzing content...")
        analysis = self.analyze_chunks(chunks)
        
        self.print_analysis(analysis)


def main():
    """
    Main function to handle command-line arguments and execute the listing.
    """
    parser = argparse.ArgumentParser(
        description="List all vectorized projects, bidders, and documents with statistics",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python vekty.py --list                    # List all vectorized content
  python vekty.py -l                        # Short form

This tool connects to the vector database and provides a comprehensive
overview of all embedded documents, organized by projects and bidders.
        """
    )
    
    parser.add_argument(
        '--list', '-l',
        action='store_true',
        help='List all vectorized content with statistics'
    )
    
    args = parser.parse_args()
    
    if not args.list:
        parser.print_help()
        return 1
    
    try:
        lister = VectorDatabaseLister()
        lister.list_vectorized_content()
        return 0
    except KeyboardInterrupt:
        print("\n❌ Operation cancelled by user")
        return 1
    except Exception as e:
        print(f"❌ Error: {e}")
        return 1


if __name__ == "__main__":
    exit(main())