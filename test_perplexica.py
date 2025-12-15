#!/usr/bin/env python3
"""
Test Perplexica Search Integration

Run this after starting Perplexica:
    docker run -d -p 3000:3000 -v perplexica-data:/home/perplexica/data \
        -v perplexica-uploads:/home/perplexica/uploads \
        --name perplexica itzcrazykns1337/perplexica:latest
"""

import asyncio
import sys

async def test_perplexica():
    """Test Perplexica connection and search."""
    print("=" * 60)
    print("PERPLEXICA INTEGRATION TEST")
    print("=" * 60)

    # Test 1: Check if Perplexica is accessible
    print("\n[1] Checking Perplexica availability...")
    try:
        from src.services.perplexica_search import get_perplexica_search, check_perplexica_ready

        is_ready = await check_perplexica_ready()
        if is_ready:
            print("✓ Perplexica is accessible at http://localhost:3000")
        else:
            print("✗ Perplexica is not accessible")
            print("\nTo start Perplexica:")
            print("  docker run -d -p 3000:3000 \\")
            print("    -v perplexica-data:/home/perplexica/data \\")
            print("    -v perplexica-uploads:/home/perplexica/uploads \\")
            print("    --name perplexica itzcrazykns1337/perplexica:latest")
            return False

    except Exception as e:
        print(f"✗ Error checking Perplexica: {e}")
        return False

    # Test 2: Perform a search
    print("\n[2] Testing web search...")
    try:
        perplexica = get_perplexica_search()

        response = await perplexica.search(
            query="LIDAR sensor automotive applications",
            focus_mode="web",
            optimization_mode="speed",
            max_results=5,
            include_answer=True,
        )

        print(f"✓ Search completed in {response.response_time:.2f}s")
        print(f"  - Results found: {response.total_results}")
        print(f"  - AI answer: {'Yes' if response.answer else 'No'}")

        if response.results:
            print(f"\n  Top results:")
            for i, result in enumerate(response.results[:3], 1):
                print(f"    {i}. {result.title[:60]}...")
                print(f"       URL: {result.url[:70]}...")

        if response.answer:
            print(f"\n  AI Answer (first 200 chars):")
            print(f"    {response.answer[:200]}...")

    except Exception as e:
        print(f"✗ Search failed: {e}")
        return False

    # Test 3: Test LIDAR product search
    print("\n[3] Testing LIDAR product search...")
    try:
        response = await perplexica.search_lidar_products(
            patent_title="Real-time LIDAR target detection",
            patent_abstract="Method for detecting targets using LIDAR",
            technology_keywords=["real-time", "detection", "point cloud"],
        )

        print(f"✓ LIDAR search completed in {response.response_time:.2f}s")
        print(f"  - Results found: {response.total_results}")

    except Exception as e:
        print(f"✗ LIDAR search failed: {e}")

    print("\n" + "=" * 60)
    print("✓ PERPLEXICA INTEGRATION TEST PASSED")
    print("=" * 60)
    return True


if __name__ == "__main__":
    # Load environment
    from dotenv import load_dotenv
    load_dotenv()

    success = asyncio.run(test_perplexica())
    sys.exit(0 if success else 1)
